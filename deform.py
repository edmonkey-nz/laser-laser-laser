"""
deform.py — seeded decay for the custom shape: drip, dissolve, shatter, fray.

A *seed* is a place on the outline where the decay starts, stored as u, the
fraction of the way round the closed outline by arc length (0..1, from the
first clicked point). Because it is a position along the outline rather
than a point in space, it travels with the outline: move a corner in the
editor and the drip stays on the same edge.

Each seed has an age. Its *progress* (0..1) comes from the age and the
`def_life` setting — STATIC (fully formed at once, so the amount fader is
the whole control: put the LFO or an audio band on it), GROW (develops over
a few seconds and holds) or LOOP (develops, holds, heals, repeats). Each
seed's influence spreads along the outline from u as it develops.

Modes, and what each does to the beam:

  * **drip** — the outline runs downward in narrow tongues, as paint does.
    Screen-down, whatever the spin. Geometry changes, so the result is
    resampled by arc length afterwards: a long drip gets its share of
    samples instead of being crossed in a few, and nothing bunches.
  * **dissolve** — the outline is eaten away grain by grain, spreading from
    the seed. Intensity only: the path is untouched and the galvos travel
    the eaten part dark, the same trade as dotify.
  * **shatter** — the outline cracks into pieces near the seed, which fly
    apart, turn and fall. Each piece moves rigidly, so its sample spacing
    is unchanged; the cracks are blanked travel, and the travel samples
    are interpolated between the pieces either side so the dark jump is
    spread over several samples instead of taken in one.
  * **fray** — the outline boils and frays near the seed: displacement
    along the normal by moving noise. Resampled afterwards like drip.

Every displacement is bounded (the *_MAX constants), so nothing here can
throw the figure across the field; anything pushed off the field is
blanked downstream by the engine's off-field guard, like any other shape.

The per-seed variation (how many drips, their lengths, the crack layout)
comes from a generator seeded by the seed's own u. A recalled pattern
therefore decays the same way every time.
"""

import numpy as np

TWO_PI = 2.0 * np.pi

DEFORM_MODES = ["drip", "dissolve", "shatter", "fray"]
# NOTE: append only — the index is p["def_mode"], persisted in patterns.
DEFORM_LIFE = ["static", "grow", "loop"]
# NOTE: append only — the index is p["def_life"].

MAX_SEEDS = 8

# Influence half-width along the outline, as a fraction of the perimeter,
# at spread 0 and 1. The spread grows from 35% to 100% of this with progress.
SPREAD_MIN = 0.03
SPREAD_MAX = 0.30

# Seconds for a seed to develop fully, at grow speed 1 and 0.
GROW_FAST = 0.4
GROW_SLOW = 8.0
# LOOP: after developing over T it holds for HOLD*T, heals over T and rests
# for REST*T before starting again.
LOOP_HOLD = 0.6
LOOP_REST = 0.4

DRIP_MAX = 0.9       # longest drip, in field half-widths at size 1
FRAY_MAX = 0.10      # largest fray displacement along the normal
SHATTER_PUSH = 0.35  # how far pieces are thrown outward
SHATTER_FALL = 0.45  # how far they fall under "gravity"
SHATTER_TURN = 1.2   # radians a piece can turn
# Crack half-width, in perimeter fraction. At 800 points 0.006 is about
# five samples a side: the blanked travel between two pieces is spread
# over ~10 samples rather than taken as a single jump.
CRACK = 0.006


def grow_time(speed):
    return GROW_SLOW + (GROW_FAST - GROW_SLOW) * float(np.clip(speed, 0, 1))


def progress(age, life, speed):
    """0..1 development of a seed of the given age (seconds)."""
    life = int(round(life)) % len(DEFORM_LIFE)
    if life == 0:
        return 1.0
    T = grow_time(speed)
    if life == 1:
        u = min(1.0, age / T)
    else:
        period = T * (2.0 + LOOP_HOLD + LOOP_REST)
        ph = (age % period) / T
        if ph < 1.0:
            u = ph
        elif ph < 1.0 + LOOP_HOLD:
            u = 1.0
        elif ph < 2.0 + LOOP_HOLD:
            u = 2.0 + LOOP_HOLD - ph
        else:
            u = 0.0
    return u * u * (3.0 - 2.0 * u)          # smoothstep: eases in and out


def _rng(us):
    return np.random.default_rng(int(us * 1_000_003) & 0x7FFFFFFF)


def _signed(uu, us):
    """Signed shortest distance along the closed outline from us to uu."""
    return ((uu - us + 0.5) % 1.0) - 0.5


def _width(p, prog):
    base = SPREAD_MIN + (SPREAD_MAX - SPREAD_MIN) * float(
        np.clip(p.get("def_spread", 0.3), 0.0, 1.0))
    return base * (0.35 + 0.65 * prog)


def _resample_closed(x, y, n):
    px = np.concatenate([x, x[:1]])
    py = np.concatenate([y, y[:1]])
    seg = np.hypot(np.diff(px), np.diff(py))
    cum = np.concatenate([[0.0], np.cumsum(seg)])
    if cum[-1] < 1e-9:
        return x, y
    s = np.linspace(0, cum[-1], n, endpoint=False)
    return np.interp(s, cum, px), np.interp(s, cum, py)


def apply(x, y, seeds, p, t, scale):
    """Deform a closed outline sampled at even arc length.

    seeds: list of (u, progress). p: the effective parameter dict.
    t: running time (seconds), for the moving modes. scale: figure size,
    so displacements stay in proportion to the figure.
    Returns x, y, lit — lit is a bool array, or None when every sample
    stays lit.
    """
    n = len(x)
    amt = float(np.clip(p.get("def_amt", 0.0), 0.0, 1.0))
    seeds = [(u, pr) for u, pr in seeds if pr * amt > 1e-4]
    if n < 8 or not seeds:
        return x, y, None
    mode = int(round(p.get("def_mode", 0))) % len(DEFORM_MODES)
    uu = np.arange(n) / n
    if mode == 0:
        return _drip(x, y, uu, seeds, p, amt, scale) + (None,)
    if mode == 1:
        return _dissolve(x, y, uu, seeds, p, amt, t)
    if mode == 2:
        return _shatter(x, y, uu, seeds, p, amt, scale)
    return _fray(x, y, uu, seeds, p, amt, t, scale) + (None,)


def _drip(x, y, uu, seeds, p, amt, scale):
    dy = np.zeros(len(x))
    for us, prog in seeds:
        r = _rng(us)
        w = _width(p, prog)
        d = _signed(uu, us)
        # a shallow sag over the whole patch, then a few narrow runs
        prof = 0.12 * prog * np.exp(-(d / w) ** 2)
        k = int(r.integers(2, 6))
        offs = r.uniform(-0.8, 0.8, k)
        lens = r.uniform(0.25, 1.0, k)
        rates = r.uniform(0.6, 1.8, k)        # some runs outpace others
        wid = r.uniform(0.06, 0.16, k)
        for j in range(k):
            run = min(1.0, prog * rates[j]) ** 1.5
            # Fourth-power profile: straight sides and a rounded, flat-ish
            # tip, which reads as a drip; a Gaussian reads as a spike.
            prof = prof + lens[j] * run * np.exp(
                -((d - offs[j] * w) / (wid[j] * w)) ** 4)
        dy = np.maximum(dy, prof)        # overlapping seeds don't stack up
    y = y - amt * DRIP_MAX * scale * dy
    return _resample_closed(x, y, len(x))


def _dissolve(x, y, uu, seeds, p, amt, t):
    s = np.zeros(len(x))
    for us, prog in seeds:
        w = _width(p, prog)
        d = _signed(uu, us)
        # flat core with a soft rim, so the eaten patch has a ragged edge
        s = np.maximum(s, amt * prog * np.exp(-(np.abs(d) / w) ** 3))
    grains = 120
    gi = np.floor(uu * grains)
    h = (np.sin(gi * 12.9898 + 78.233) * 43758.5453) % 1.0
    flick = 0.12 * np.sin(t * 9.0 + h * 40.0)
    lit = (h + flick) * 0.9 + 0.1 > s * 1.15
    return x, y, lit


def _shatter(x, y, uu, seeds, p, amt, scale):
    n = len(x)
    lit = np.ones(n, bool)
    cx, cy = float(np.mean(x)), float(np.mean(y))
    x0, y0 = x.copy(), y.copy()
    for us, prog in seeds:
        e = amt * prog
        r = _rng(us)
        w = _width(p, prog)
        d = _signed(uu, us)
        F = int(r.integers(3, 6))
        # Random piece widths, but none under a third of the average: a
        # sliver narrower than its two cracks would be all crack, and its
        # blended travel would collapse into one jump.
        wts = r.uniform(0.5, 1.5, F)
        bounds = -w + 2.0 * w * np.concatenate([[0.0], np.cumsum(wts)]) / wts.sum()
        piece = np.searchsorted(bounds, d, side="right") - 1
        inzone = (d >= -w) & (d < w)
        # one rigid transform per piece: (centre, push, turn)
        tf = []
        for k in range(F):
            m = inzone & (piece == k)
            if not m.any():
                tf.append(None)
                continue
            pcx, pcy = float(x0[m].mean()), float(y0[m].mean())
            ang = np.arctan2(pcy - cy, pcx - cx) + r.uniform(-0.5, 0.5)
            push = SHATTER_PUSH * scale * e * r.uniform(0.5, 1.0)
            fall = SHATTER_FALL * scale * e * e * r.uniform(0.4, 1.0)
            turn = SHATTER_TURN * e * r.uniform(-1.0, 1.0)
            tf.append((pcx, pcy, push * np.cos(ang),
                       push * np.sin(ang) - fall, turn))

        def place(k, idx):
            if k < 0 or k >= F or tf[k] is None:
                return x[idx], y[idx]            # outside: unmoved
            pcx, pcy, ox, oy, a = tf[k]
            ca, sa = np.cos(a), np.sin(a)
            rx, ry = x[idx] - pcx, y[idx] - pcy
            return pcx + rx * ca - ry * sa + ox, pcy + rx * sa + ry * ca + oy

        nx, ny = x.copy(), y.copy()
        for k in range(F):
            idx = np.nonzero(inzone & (piece == k))[0]
            if len(idx):
                nx[idx], ny[idx] = place(k, idx)
        # Cracks open as the piece moves: blanked, and the travel through
        # them blends from one side's transform to the other's.
        g = CRACK * min(1.0, 4.0 * e)
        if g * n >= 1.0:
            for j, b in enumerate(bounds):
                idx = np.nonzero(np.abs(d - b) < g)[0]
                if not len(idx):
                    continue
                ax, ay = place(j - 1, idx)
                bx, by = place(j, idx)
                f = np.clip((d[idx] - (b - g)) / (2.0 * g), 0.0, 1.0)
                f = f * f * (3.0 - 2.0 * f)
                nx[idx] = ax + (bx - ax) * f
                ny[idx] = ay + (by - ay) * f
                lit[idx] = False
        x, y = nx, ny
    return x, y, lit


def _fray(x, y, uu, seeds, p, amt, t, scale):
    n = len(x)
    disp = np.zeros(n)
    for us, prog in seeds:
        r = _rng(us)
        w = _width(p, prog)
        d = _signed(uu, us)
        env = amt * prog * np.exp(-(d / w) ** 2)
        # Integer cycle counts keep the noise periodic around the outline,
        # so a seed near the first point does not tear the loop open.
        freqs = r.integers(14, 70, 4)
        phs = r.uniform(0, TWO_PI, 4)
        spd = r.uniform(-4.0, 4.0, 4)
        amps = np.array([1.0, 0.6, 0.4, 0.25])
        nz = sum(amps[i] * np.sin(TWO_PI * freqs[i] * uu + phs[i] + t * spd[i])
                 for i in range(4)) / amps.sum()
        disp = disp + env * nz
    # unit normal from the periodic tangent
    tx = np.roll(x, -1) - np.roll(x, 1)
    ty = np.roll(y, -1) - np.roll(y, 1)
    mag = np.maximum(np.hypot(tx, ty), 1e-9)
    k = FRAY_MAX * scale
    x = x + k * np.clip(disp, -1.5, 1.5) * (ty / mag)
    y = y - k * np.clip(disp, -1.5, 1.5) * (tx / mag)
    return _resample_closed(x, y, n)
