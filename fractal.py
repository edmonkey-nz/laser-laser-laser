"""
fractal.py — fractal curves for the "fractal" shape.

Three fractals, each drawn as ONE closed curve, because that is the only
kind of figure this output path draws without a blanked jump:

  * **koch** — the Koch snowflake, generalised (Cesàro): the bump angle is
    continuous, so morph walks from an inward "anti-snowflake" through the
    plain polygon to the classic snowflake and beyond.
  * **tree** — a binary branching tree, the bifurcation fractal. Drawn as
    an Euler tour (up every branch and back down it), which retraces each
    branch rather than jumping between them — the same trade the 3D
    wireframes make, for the same reason (docs/SAFETY.md §6).
  * **julia** — an equipotential of a Julia set, traced live: its c moves
    along a path through the Mandelbrot set as morph moves, so the
    oscillator or an audio band on morph morphs the set continuously
    (see `JuliaCurve`).
  * **mandelbrot** — an *equipotential line* of the Mandelbrot set: the
    closed curve on which the escape-time potential G(c) is constant. Every
    such line is a single Jordan curve around the set (the set is
    connected), and as the level drops toward zero it hugs the boundary
    ever closer. A filled fractal cannot be drawn by a beam; its
    equipotentials can, exactly.

Depth is continuous in all three. The fader steps in whole levels, but the
oscillator and the audio routing drive ratio A smoothly, and the fractional
part grows the newest level in: Koch spikes rise out of flat edges, tree
twigs grow from their branch tips, and the Mandelbrot line interpolates
between neighbouring equipotentials. That is what makes the depth playable
rather than a staircase.

Zoom dives into the figure about a point that is self-similar under it (a
snowflake corner, the tree's spiral limit, a chosen spot on the Mandelbrot
boundary), and adds depth as it goes, so new detail keeps arriving. Parts
of the figure pushed out of the window are blanked and their travel is
compressed: see `window_resample`.

Mandelbrot cost. The equipotentials are traced once per session by Newton
descent (see `MandelbrotTable`), a few levels per frame under a time budget
so the render loop never stalls on it, and then only interpolated. Koch and
tree are rebuilt every frame from scratch; both are a handful of vectorised
numpy passes.
"""

import time

import numpy as np

TWO_PI = 2.0 * np.pi

FRACTAL_TYPES = ["koch", "tree", "mandelbrot", "julia"]
# NOTE: append only. The index is p["frac_type"] and is persisted in
# patterns.json, exactly like SHAPE_NAMES.

# Zoom fader 0..1 maps exponentially onto 1..ZOOM_MAX. 27 is three Koch
# self-similarity steps at the classic angle.
ZOOM_MAX = 27.0

# Off-window travel costs this fraction of the samples lit travel does.
# Same idea as the landscape's dark weight: blanked travel can be crossed
# quickly, and the samples are better spent on what is visible. Not zero —
# at zero a long dark stretch is crossed in one step, which is a galvo jump.
DARK_WEIGHT = 0.1

# ----------------------------------------------------------------- koch

KOCH_MAX_ANGLE = np.radians(80.0)   # bump angle at morph 0 and 1
KOCH_MAX_DEPTH = 7
# Vertex ceiling for one frame. The beam cannot resolve anything like this
# many — at 800 points a depth-4 snowflake already gets one sample per
# vertex — but zoom only shows a fraction of the curve, and that fraction
# needs the detail.
KOCH_MAX_VERTS = 16000

# ----------------------------------------------------------------- tree

TREE_MAX_DEPTH = 11                 # 4095 branches, ~8k tour vertices
TREE_MIN_SPREAD = np.radians(10.0)  # branch spread at morph 0
TREE_MAX_SPREAD = np.radians(180.0)  # ... and at morph 1 (a T-junction)

# ----------------------------------------------------------- mandelbrot

# Level range ratio A walks. MAND_G_TOP is the smooth blob at ratio A = 1;
# the deep end is wherever the traced table stops (see MandelbrotTable).
MAND_G_TOP = 0.12
MAND_G0 = 1.5          # level the descent starts from (near-circle)
MAND_G_MIN = 2e-4      # deepest level attempted
MAND_RATIO = 0.82      # level step: g_next = g * MAND_RATIO
MAND_GAP = 0.008       # refine until neighbouring points are this close
MAND_CAP = 12000       # points per level, ceiling
MAND_LN_R = np.log(1e4)  # escape radius for the Böttcher approximation
MAND_BUDGET = 0.003    # seconds of tracing allowed per frame
# Normalisation of the c-plane into the [-1, 1] window: the set spans
# about -2..0.47 on the real axis and +-1.12 on the imaginary.
MAND_CX = -0.765
MAND_SCALE = 1.3
# Zoom targets, chosen by ratio B (cycled). All on tips and antennae, on
# purpose: equipotentials close in on a tip quickly and on a valley very
# slowly, so a dive into seahorse valley at any depth this table reaches
# shows a smooth wave, not the seahorses. These were picked by rendering.
MAND_SPOTS = [
    complex(-0.765, 0.0),        # the whole set, centred
    complex(-0.1011, 0.9563),    # the antenna above the period-3 bulb
    complex(-1.7685, 0.0),       # the spike and its minibrot
    complex(-1.25, 0.25),        # where the period-2 bulb meets its buds
    complex(-0.16, 1.04),        # the antenna tip
]


def zoom_factor(z):
    return float(ZOOM_MAX ** np.clip(z, 0.0, 1.0))


# ------------------------------------------------------------ endless dive
#
# Koch and tree are exactly self-similar about their zoom focus: magnify by
# one similarity ratio (1/a for Koch, 1/ratio for the tree), add one level
# of depth, and the picture in the window is the one you started with (the
# tree's also turned by half a fork angle, so its dive spirals). So a dive
# can loop forever. Once the zoom is past LOOP_Z0, where the window sees
# only the self-similar neighbourhood of the focus, the engine wraps it back
# by one ratio every time it crosses LOOP_Z0 times the ratio. Depth drops by
# exactly one level at the same moment, and nothing on screen changes.
#
# Three things have to hold for the wrap to be invisible, and each is
# handled where it arises: the normalising scale must not depend on depth
# (it is taken from a fixed reference depth), the pan toward the focus must
# be finished (`_pull` reaches 0 at LOOP_Z0), and the view must not run out
# of vertices however deep it goes (everything outside the view is culled
# while the curve is built, so the cost tracks what is visible).

KOCH_LOOP_Z0 = 10.0
TREE_LOOP_Z0 = 12.0
# Where on screen the focus ends up once the pan is done. The snowflake
# corner hangs its curve downward, so it is parked near the top of the
# window, where the curve below it fills the view; centred, half the
# window was empty.
KOCH_FOCUS_SCREEN = (0.0, 0.7)
KOCH_DIVE_DEPTH = 16    # with culling, depth is cheap; this is a backstop
TREE_DIVE_DEPTH = 15


def dive_loop(kind, p):
    """(ln Z0, ln ratio) of a type's self-similar loop, or None if it has
    none (the Mandelbrot and Julia sets are not exactly self-similar, so a
    dive into them stops at ZOOM_MAX)."""
    if kind == "koch":
        ang = (np.clip(p["morph"], 0.0, 1.0) - 0.5) * 2.0 * KOCH_MAX_ANGLE
        return np.log(KOCH_LOOP_Z0), np.log(2.0 + 2.0 * np.cos(ang))
    if kind == "tree":
        return np.log(TREE_LOOP_Z0), -np.log(_tree_ratio(p))
    return None


def _pull(zf, z0):
    """How much of the focus offset is left un-panned at zoom zf: 1 at no
    zoom, 0 from z0 on. Reaching exactly 0 is what lets a loop wrap without
    a jump; a pull of 1/zf never quite gets there."""
    if zf <= 1.0:
        return 1.0
    return float(np.clip((1.0 / zf - 1.0 / z0) / (1.0 - 1.0 / z0), 0.0, 1.0))


def _view(x, y, fx, fy, zf, z0, rot=0.0, target=(0.0, 0.0)):
    """Magnify by zf about the focus (fx, fy), turned by rot, while panning
    the focus toward `target` on screen: at zf = 1 nothing moves, and from
    z0 on the focus sits exactly on the target."""
    pull = _pull(zf, z0)
    dx, dy = x - fx, y - fy
    if rot:
        c, s = np.cos(rot), np.sin(rot)
        dx, dy = dx * c - dy * s, dx * s + dy * c
    sx = fx * pull + target[0] * (1.0 - pull)
    sy = fy * pull + target[1] * (1.0 - pull)
    return dx * zf + sx, dy * zf + sy


def _view_circle(fx, fy, zf, z0, rot=0.0, target=(0.0, 0.0)):
    """Centre and radius, in the figure's own coordinates, of a circle
    covering everything the window can show at this zoom."""
    pull = _pull(zf, z0)
    sx = fx * pull + target[0] * (1.0 - pull)
    sy = fy * pull + target[1] * (1.0 - pull)
    ox, oy = -sx / zf, -sy / zf
    if rot:
        c, s = np.cos(-rot), np.sin(-rot)
        ox, oy = ox * c - oy * s, ox * s + oy * c
    return fx + ox, fy + oy, np.sqrt(2.0) / zf


def window_resample(x, y, n):
    """Resample a closed polyline to n points, spending most of them on
    the part inside the [-1, 1] window.

    Returns x, y, fade. Segments with both ends inside are lit (fade 1) and
    weighted 1; any other segment is blanked travel, weighted DARK_WEIGHT
    and clamped onto the window boundary, so the galvos slide along the
    edge in the dark instead of being thrown to wherever a zoomed-out
    coordinate lands. Unzoomed and fully inside, this is exactly the
    equal-arc-length resample every other shape uses.
    """
    inside = (np.abs(x) <= 1.0 + 1e-9) & (np.abs(y) <= 1.0 + 1e-9)
    # Clamp before measuring: the travel that matters is the path the
    # galvos will actually take, along the window edge, not the length of
    # the figure out beyond it (which zoom makes enormous).
    x = np.clip(x, -1.0, 1.0)
    y = np.clip(y, -1.0, 1.0)
    px = np.concatenate([x, x[:1]])
    py = np.concatenate([y, y[:1]])
    seg = np.hypot(np.diff(px), np.diff(py))
    lit_seg = inside & np.roll(inside, -1)
    w = np.where(lit_seg, 1.0, DARK_WEIGHT)
    cum = np.concatenate([[0.0], np.cumsum(seg * w)])
    if cum[-1] < 1e-9:
        # Collapsed to a point: never hand that on (a parked beam). Same
        # small-circle fallback _resample_closed uses.
        t = np.linspace(0, TWO_PI, n, endpoint=False)
        return 0.15 * np.cos(t), 0.15 * np.sin(t), np.ones(n)
    s = np.linspace(0.0, cum[-1], n, endpoint=False)
    xs = np.interp(s, cum, px)
    ys = np.interp(s, cum, py)
    idx = np.clip(np.searchsorted(cum, s, side="right") - 1, 0, len(seg) - 1)
    fade = lit_seg[idx].astype(float)
    return xs, ys, fade


# ----------------------------------------------------------------- koch

def _koch_step(P, ang, view=None):
    """Replace every edge A->B of the closed polygon P with the four-edge
    Koch generator at bump angle ang (radians; negative bumps inward).

    view = (cx, cy, radius): edges whose whole future detail lies outside
    that circle are left as a straight chord instead. The curve stays
    closed — the chord is still there, just not subdivided — and it is off
    screen, so it is blanked travel either way. Everything a Koch edge ever
    grows lies within |AB| of its midpoint for bump angles up to 80
    degrees (the bumps sum to under 0.71 |AB| high), which is the test."""
    B = np.roll(P, -1, axis=0)
    D = B - P
    a = 1.0 / (2.0 + 2.0 * np.cos(ang))     # sub-edge length, fraction of |D|
    # Outward normal for a counter-clockwise polygon is the right-hand one.
    N = np.stack([D[:, 1], -D[:, 0]], axis=1)
    p1 = P + a * D
    peak = p1 + a * (D * np.cos(ang) + N * np.sin(ang))
    p3 = B - a * D
    blocks = np.stack([P, p1, peak, p3], axis=1)
    if view is None:
        return blocks.reshape(-1, 2)
    cx, cy, rad = view
    mid = P + 0.5 * D
    reach = np.hypot(D[:, 0], D[:, 1])
    vis = np.hypot(mid[:, 0] - cx, mid[:, 1] - cy) <= rad + reach
    keep = np.ones((len(P), 4), bool)
    keep[~vis, 1:] = False
    return blocks[keep]


def koch(n, p, zf):
    """Generalised Koch snowflake. ratio A = depth (A-1 levels), ratio B =
    base polygon sides (3..8), morph = bump angle, bipolar: 0.5 is the flat
    polygon, above bumps outward (the snowflake proper at ~0.875), below
    bumps inward. zf is the zoom factor (the engine owns the dive)."""
    sides = int(np.clip(round(p["ratio_b"]), 3, 8))
    ang = (np.clip(p["morph"], 0.0, 1.0) - 0.5) * 2.0 * KOCH_MAX_ANGLE
    a = 1.0 / (2.0 + 2.0 * np.cos(ang))
    zf = max(1.0, float(zf))
    th = np.arange(sides) * (TWO_PI / sides) + np.pi / 2   # CCW, corner on top
    base = np.stack([np.cos(th), np.sin(th)], axis=1)

    # Normalising radius from a fixed reference depth, never from the depth
    # being drawn: a scale that changed with depth would jump at every wrap
    # of an endless dive. Only ever shrinks, so moving morph through the
    # inward half does not pump the size up.
    ref = base
    for _ in range(3):
        ref = _koch_step(ref, ang)
    r = max(1.0, float(np.max(np.hypot(ref[:, 0], ref[:, 1]))))

    # Diving in by 1/a is one self-similarity step about a corner, so one
    # more level of detail keeps the on-screen detail constant.
    depth = max(0.0, float(p["ratio_a"]) - 1.0) + np.log(zf) / np.log(1.0 / a)
    zoomed = zf > 1.0 + 1e-6
    if zoomed:
        depth = min(depth, float(KOCH_DIVE_DEPTH))
        vcx, vcy, vr = _view_circle(0.0, 1.0 / r, zf, KOCH_LOOP_Z0,
                                    target=KOCH_FOCUS_SCREEN)
        view = (vcx * r, vcy * r, vr * r)      # into unnormalised units
    else:
        cap = int(np.floor(np.log(KOCH_MAX_VERTS / sides) / np.log(4.0)))
        depth = min(depth, float(min(KOCH_MAX_DEPTH, cap)))
        view = None
    full = int(np.floor(depth))
    frac = depth - full

    P = base
    for _ in range(full):
        P = _koch_step(P, ang, view)
        if len(P) > KOCH_MAX_VERTS:
            frac = 0.0                         # backstop: stop refining
            break
    if frac > 1e-3:
        # The newest level grows in: at frac 0 its bumps are flat, which is
        # exactly the previous level's geometry, so depth is continuous.
        P = _koch_step(P, ang * frac, view)
    x, y = P[:, 0] / r, P[:, 1] / r
    if zoomed:
        # The top corner (0, 1/r) is a fixed point of the self-similarity.
        x, y = _view(x, y, 0.0, 1.0 / r, zf, KOCH_LOOP_Z0,
                     target=KOCH_FOCUS_SCREEN)
    return window_resample(x, y, n)


# ----------------------------------------------------------------- tree

_TOURS = {}
TREE_FIT_DEPTH = 9     # reference depth for the normalising box


def _tour(depth):
    """Euler tour of the complete binary tree of the given depth, as heap
    indices (root 1, children 2i and 2i+1): every branch is entered, its
    subtrees toured, and left again via its own tip. Cached per depth."""
    t = _TOURS.get(depth)
    if t is not None:
        return t
    t = np.array([1], dtype=np.int64)
    for _ in range(depth):
        k = 2 ** np.floor(np.log2(t)).astype(np.int64)   # 2^relative depth
        t = np.concatenate([[1], t + k, [1], t + 2 * k, [1]])
    _TOURS[depth] = t
    return t


def _tree_ratio(p):
    return 0.55 + (np.clip(p["ratio_b"], 1.0, 12.0) - 1.0) / 11.0 * 0.30


def _tree_nodes(levels, ratio, half, frac=0.0, view=None):
    """Branch tips of the tree, indexed by heap index (root 1, children 2i
    and 2i+1), and which are visible.

    With a view circle (cx, cy, r) in tree units, a node is only built if
    its subtree can reach the view: the subtree hangs from the parent's tip
    and its branches sum to at most L / (1 - ratio), and a child's circle
    lies inside its parent's, so an invisible node's children are never
    computed at all. That is what keeps an endless dive's cost tied to
    what is on screen rather than to the depth it has reached."""
    count = 2 ** (levels + 1)
    tip = np.zeros((count, 2))
    vis = np.zeros(count, bool)
    tip[1] = (0.0, 1.0)                            # trunk: (0,0) -> (0,1)
    vis[1] = True
    idx = np.array([1])
    ang = np.array([np.pi / 2])
    reach = 1.0 / (1.0 - ratio)
    if view is not None:
        vcx, vcy, vr = view
        vis[1] = np.hypot(vcx, vcy) <= vr + reach
        if not vis[1]:
            return tip, vis
    for lv in range(1, levels + 1):
        ch = np.concatenate([2 * idx, 2 * idx + 1])
        ca = np.concatenate([ang + half, ang - half])
        par = ch // 2
        L = ratio ** lv
        if lv == levels and frac > 1e-3:
            L *= frac                              # newest twigs grow in
        tip[ch, 0] = tip[par, 0] + L * np.cos(ca)
        tip[ch, 1] = tip[par, 1] + L * np.sin(ca)
        if view is not None:
            ok = np.hypot(tip[par, 0] - vcx, tip[par, 1] - vcy) \
                <= vr + ratio ** lv * reach
            ch, ca = ch[ok], ca[ok]
        vis[ch] = True
        idx, ang = ch, ca
        if not len(idx):
            break
    return tip, vis


def tree(n, p, zf):
    """Binary branching tree. ratio A = branching levels, ratio B = branch
    length ratio (0.55..0.85), morph = spread between the two children of
    each fork (10..180 degrees) — the bifurcation angle. zf is the zoom
    factor (the engine owns the dive)."""
    ratio = _tree_ratio(p)
    spread = TREE_MIN_SPREAD + np.clip(p["morph"], 0.0, 1.0) * (
        TREE_MAX_SPREAD - TREE_MIN_SPREAD)
    half = 0.5 * spread
    zf = max(1.0, float(zf))
    zoomed = zf > 1.0 + 1e-6
    step = np.log(1.0 / ratio)
    depth = max(1.0, float(p["ratio_a"])) + np.log(zf) / step
    depth = min(depth, float(TREE_DIVE_DEPTH if zoomed else TREE_MAX_DEPTH))
    full = int(np.floor(depth))
    frac = depth - full
    levels = full + (1 if frac > 1e-3 else 0)     # branchings below the trunk

    # The fixed point of "always take the left branch": the subtree at
    # node 2 is the whole tree scaled by `ratio` and turned by `half` about
    # it, so diving in there is self-similar. Summed far enough that the
    # remainder is invisible.
    fx, fy, a = 0.0, 1.0, np.pi / 2
    L = 1.0
    for _ in range(80):
        a += half
        L *= ratio
        fx += L * np.cos(a)
        fy += L * np.sin(a)

    # Normalising box from the full-length tree at a fixed reference depth,
    # never from the depth being drawn (see the Koch note). Cheap: the
    # reference tree is small.
    rt, _ra = _tree_nodes(TREE_FIT_DEPTH, ratio, half)
    xs = np.concatenate([[0.0], rt[1:, 0]])
    ys = np.concatenate([[0.0], rt[1:, 1]])
    cx = 0.5 * (xs.max() + xs.min())
    cy = 0.5 * (ys.max() + ys.min())
    s = max(0.5 * np.ptp(xs), 0.5 * np.ptp(ys), 1e-9)
    fx, fy = (fx - cx) / s, (fy - cy) / s

    # The view turns half a fork angle per similarity step, the other way
    # to the subtree, which is what makes the picture repeat exactly.
    rot = -half * np.log(zf) / step if zoomed else 0.0
    view = None
    if zoomed:
        vcx, vcy, vr = _view_circle(fx, fy, zf, TREE_LOOP_Z0, rot)
        # back into the tree's own units for the cull
        view = (vcx * s + cx, vcy * s + cy, vr * s)
    tip, vis = _tree_nodes(levels, ratio, half, frac, view)
    order = _tour(levels)
    if view is not None:
        # Culled subtrees drop out of the tour as whole blocks, which
        # leaves it closed: the parent's tip is simply visited twice.
        order = order[vis[order]]
        if len(order) == 0:
            order = np.array([1])
    tipn = (tip - (cx, cy)) / s
    base_pt = np.array([[(0.0 - cx) / s, (0.0 - cy) / s]])
    pts = np.vstack([base_pt, tipn[order]])
    x, y = pts[:, 0], pts[:, 1]
    if zoomed:
        x, y = _view(x, y, fx, fy, zf, TREE_LOOP_Z0, rot)
    return window_resample(x, y, n)


# ----------------------------------------------------------- mandelbrot

class MandelbrotTable:
    """Equipotential lines of the Mandelbrot set, traced by Newton descent.

    A point c on the level-g equipotential at external angle theta solves
    Phi(c) = exp(g + 2 pi i theta), where Phi is the Böttcher map. For an
    iterate count m with exp(2^(m-1) g) past the escape radius,
    Phi(c)^(2^(m-1)) is z_m(c) to good accuracy, so each point solves the
    polynomial equation z_m(c) = exp(2^(m-1) (g + 2 pi i theta)).

    Every point keeps its theta, and the level is stepped down gradually,
    each step's Newton solve starting from the last step's answer — far
    out the line is nearly a circle, and every step is a small move. Points
    are inserted (bisecting theta) wherever neighbours drift apart, so the
    resolution follows the detail. Every level shares the thetas of the
    level above it, which is what lets `curve()` interpolate between two
    levels point by point.

    The descent stops at the first level that fails its checks: a point
    that will not converge, or an inserted point that lands away from its
    neighbours (Newton found the same angle on a different branch). Deep
    levels approach the cusps of the set very slowly and tracing them gets
    harder; on this machine it reached about 3e-4, which is past the detail
    an 800-point frame can draw anyway.
    """

    def __init__(self):
        theta = np.arange(256) / 256.0
        c = np.exp(MAND_G0 + 1j * TWO_PI * theta)
        c = self._newton(theta, c, MAND_G0, iters=40, lim=1.0)
        self._theta, self._c, self._g = theta, c, MAND_G0
        self.levels = []            # (log g, theta, c), shallow to deep
        self.done = False
        # Down to the first stored level now (about 20 ms, once), so the
        # very first frame already has a curve inside the window.
        while not self.levels and not self.done:
            self.done = not self._descend_one()

    @staticmethod
    def _newton(theta, c, g, iters=6, lim=None):
        # Step ceiling. Far out a level step moves points a long way, so
        # the cap scales with the level; deep down it is what keeps a
        # near-singular derivative from flinging a point onto another
        # branch of the polynomial.
        if lim is None:
            lim = 0.05 + g
        m = 1 + int(np.ceil(np.log2(MAND_LN_R / g)))
        k = 2.0 ** (m - 1)
        target = np.exp(k * g) * np.exp(1j * TWO_PI * ((theta * k) % 1.0))
        for _ in range(iters):
            z = c.copy()
            dz = np.ones_like(c)
            with np.errstate(all="ignore"):
                # a point that has wandered far out overflows here; its
                # step comes out non-finite and is discarded below
                for _ in range(m - 1):
                    dz = 2.0 * z * dz + 1.0
                    z = z * z + c
                step = (z - target) / dz
                mag = np.abs(step)
                ok = np.isfinite(mag)
                scale = np.where(ok, np.minimum(1.0, lim / np.maximum(
                    mag, 1e-300)), 0.0)
            c = c - np.where(ok, step, 0.0) * scale
        return c

    def _descend_one(self):
        g = self._g * MAND_RATIO
        theta = self._theta
        c = self._newton(theta, self._c, g)
        for _ in range(4):
            cn = np.roll(c, -1)
            gap = np.abs(cn - c)
            bad = np.nonzero(gap > MAND_GAP)[0]
            if len(bad) == 0 or len(theta) + len(bad) > MAND_CAP:
                break
            tn = np.roll(theta, -1)
            tn = np.where(tn < theta, tn + 1.0, tn)
            nt = ((theta[bad] + tn[bad]) * 0.5) % 1.0
            nc = self._newton(nt, (c[bad] + cn[bad]) * 0.5, g, iters=8)
            gp = gap[bad]
            good = (np.abs(nc - c[bad]) < gp) & (np.abs(nc - cn[bad]) < gp)
            if not good.any():
                break
            theta = np.concatenate([theta, nt[good]])
            c = np.concatenate([c, nc[good]])
            o = np.argsort(theta)
            theta, c = theta[o], c[o]
        maxgap = np.max(np.abs(np.roll(c, -1) - c))
        if not np.all(np.isfinite(c)) or maxgap > 4.0 * MAND_GAP:
            return False
        self._theta, self._c, self._g = theta, c, g
        if g <= MAND_G_TOP * 1.0001 / MAND_RATIO:
            self.levels.append((np.log(g), theta, c))
        return g > MAND_G_MIN

    def advance(self, budget=MAND_BUDGET):
        """Trace more levels until the time budget is spent. Always makes
        at least one step, so the table cannot stall at nothing."""
        if self.done:
            return
        t0 = time.perf_counter()
        while True:
            if not self._descend_one():
                self.done = True
                return
            if time.perf_counter() - t0 > budget:
                return

    def curve(self, g):
        """The equipotential at level g as complex points, interpolated
        between the two traced levels around it (clamped to the table)."""
        lv = self.levels
        if not lv:
            return self._c
        lg = np.log(max(g, 1e-12))
        if lg >= lv[0][0]:
            return lv[0][2]
        if lg <= lv[-1][0]:
            return lv[-1][2]
        i = 0
        while lv[i + 1][0] > lg:
            i += 1
        (l0, t0, c0), (l1, t1, c1) = lv[i], lv[i + 1]
        u = (l0 - lg) / (l0 - l1)
        # The deeper level's thetas include the shallower level's, so the
        # shallower line is evaluated at the deeper thetas and blended.
        a_re = np.interp(t1, t0, c0.real, period=1.0)
        a_im = np.interp(t1, t0, c0.imag, period=1.0)
        return (1.0 - u) * (a_re + 1j * a_im) + u * c1

    def deepest(self):
        return float(np.exp(self.levels[-1][0])) if self.levels else MAND_G0


def mandelbrot(n, p, zf, table):
    """Mandelbrot equipotential. ratio A = depth (1 a smooth blob, 12 the
    deepest traced line), ratio B = zoom target (cycles through
    MAND_SPOTS). Zoom deepens the line as it magnifies."""
    table.advance()
    deep = table.deepest()
    u = (np.clip(float(p["ratio_a"]), 1.0, 12.0) - 1.0) / 11.0
    g = MAND_G_TOP * (MAND_G_MIN / MAND_G_TOP) ** u
    zf = max(1.0, float(zf))
    g = max(g / zf, deep)
    c = table.curve(g)
    x = (c.real - MAND_CX) / MAND_SCALE
    y = c.imag / MAND_SCALE
    if zf > 1.0 + 1e-6:
        spot = MAND_SPOTS[(int(round(p["ratio_b"])) - 1) % len(MAND_SPOTS)]
        x, y = _view(x, y, (spot.real - MAND_CX) / MAND_SCALE,
                     spot.imag / MAND_SCALE, zf, ZOOM_MAX)
    return window_resample(x, y, n)


# ----------------------------------------------------------------- julia

# c follows one of these paths as morph goes 0 -> 1 (and back to the start,
# so a saw on morph loops seamlessly). Chosen by ratio B, cycled.
#   cardioid  — just inside the main cardioid's edge: every set on the way
#               is one connected loop, from circle-like to deeply curled.
#   0.7885    — the classic animation circle |c| = 0.7885, which leaves the
#               Mandelbrot set and comes back, so the Julia set breaks up
#               into dust and re-forms (see the critical-level clamp).
#   bulb      — around the period-2 bulb: the basilica family.
JULIA_PATHS = ["cardioid", "0.7885", "bulb"]
JULIA_G_TOP = 0.15
JULIA_G_MIN = 5e-4
JULIA_SCALE = 1.85      # |z| that maps to the window edge
JULIA_N0 = 2048         # starting angles, before refinement
JULIA_CAP = 10000
# Below the critical point's own potential the equipotential is no longer
# one loop (it pinches into a figure eight and splits), so the level is
# held this far above it. Zero whenever c is inside the Mandelbrot set.
JULIA_CRIT_MARGIN = 1.25


def julia_c(p):
    path = (int(round(p["ratio_b"])) - 1) % len(JULIA_PATHS)
    t = TWO_PI * (float(np.clip(p["morph"], 0.0, 1.0)))
    if path == 0:
        e = np.exp(1j * t)
        return 0.985 * (0.5 * e - 0.25 * e * e)
    if path == 1:
        return 0.7885 * np.exp(1j * t)
    return -1.0 + 0.245 * np.exp(1j * t)


def _crit_level(c):
    """Potential of the critical point 0 under z^2 + c: 0 if it never
    escapes (c in the Mandelbrot set)."""
    z = 0j
    for k in range(1, 80):
        z = z * z + c
        if abs(z) > 1e6:
            return np.log(abs(z)) / 2.0 ** k
    return 0.0


def _julia_backward(theta, g, c, switch=None, left=None, right=None):
    """Points at external angles theta on the level-g equipotential of the
    Julia set of z^2 + c, by running the map backwards.

    Far out the Böttcher coordinate is the identity, so the point at angle
    theta on the level-2^m g curve is w = exp(2^m (g + 2 pi i theta)), with
    a huge radius. Each step back is z = sqrt(w - c), and the whole problem
    is which of the two roots. Two rules, each used where it is sound:

      * While every |w| exceeds |c|, the argument is carried analytically:
        arg(w - c) = arg(w) + arg(1 - c/w), and with |c/w| < 1 that second
        term never leaves (-pi/2, pi/2), so no unwrapping can go wrong.
        Needed because out there the curve winds round thousands of times
        and neighbouring samples are half a turn apart.
      * Closer in, each root is chosen to be continuous with its neighbour
        along the curve (a cumulative product of pairwise signs). By then
        the curve winds only a few times, so neighbours are genuinely close.

    Exact (up to the far-out approximation, at radius 1e4) and stateless:
    unlike Newton continuation it does not care how far c moved since the
    last frame. The level is held above the critical point's potential by
    the caller, which is what keeps it one loop.

    Returns (z, hist, switch): hist holds every point's value at each step
    after the switch to the continuity rule, which is what lets refinement
    add points without recomputing the rest. Called with switch, left and
    right (the two neighbours' hist columns), it computes inserted points,
    taking each step's root nearest the neighbours' midpoint.
    """
    m = max(1, int(np.ceil(np.log2(MAND_LN_R / g))))
    k = 2.0 ** m
    B = TWO_PI * k * theta          # Böttcher argument of w: exact, halves
    A = B.copy()                    # actual argument of w, unwrapped
    w = np.exp(k * g) * np.exp(1j * TWO_PI * ((theta * k) % 1.0))
    ac = abs(c)
    hist = []
    for step in range(m):
        d = w - c
        B = 0.5 * B
        if switch is None:
            if np.min(np.abs(w)) <= 1.05 * ac:
                switch = step
        analytic = switch is None or step < switch
        if analytic:
            A = 0.5 * (A + np.angle(d / w))
            z = np.sqrt(np.abs(d)) * np.exp(1j * A)
        elif left is not None:
            r = np.sqrt(d)
            j = step - switch
            # the root nearer to either neighbour (one is usually close
            # even where the gap being filled is wide)
            near = np.minimum(np.abs(r - left[j]), np.abs(r - right[j]))
            far = np.minimum(np.abs(r + left[j]), np.abs(r + right[j]))
            z = np.where(near <= far, r, -r)
            hist.append(z)
        else:
            r = np.sqrt(d)
            prev = np.roll(r, 1)
            pair = np.where(np.abs(r - prev) <= np.abs(r + prev), 1.0, -1.0)
            pair[0] = 1.0
            z = r * np.cumprod(pair)
            # Global sign. The set is symmetric under z -> -z, so either
            # sign draws the same curve; what the sign decides is where
            # along it theta = 0 falls. Anchored to the Böttcher argument
            # at the sample farthest out, where arg z is closest to it, so
            # the start of the path (and the hue gradient along it) does
            # not flip from one frame to the next.
            i = int(np.argmax(np.abs(r)))
            if np.real(z[i] * np.exp(-1j * B[i])) < 0:
                z = -z
            hist.append(z)
        w = z
    if switch is None:
        switch = m
    hist = np.array(hist) if hist else np.zeros((0, len(theta)), complex)
    return w, hist, switch


class JuliaCurve:
    """The current Julia equipotential, recomputed whenever c or the level
    changes, which with morph on the oscillator is every frame.

    The angles are kept between frames: c moves a little per frame, so the
    angles last frame's refinement chose are nearly right for this one.
    Refinement then adds angles where neighbours are still too far apart,
    computing only the new points (see _julia_backward), so near-parabolic
    cusps that want thousands of extra angles do not cost a full recompute
    per pass. Points that have bunched are thinned for the next frame, so
    the set does not grow without bound over a long show.
    """

    PASSES = 8

    def __init__(self):
        self.theta = np.arange(JULIA_N0) / JULIA_N0   # the base grid
        self.key = None
        self.z = None

    def update(self, g, c):
        key = (round(g, 12), complex(round(c.real, 12), round(c.imag, 12)))
        if key == self.key:
            return self.z
        theta = self.theta
        z, hist, switch = _julia_backward(theta, g, c)
        for _ in range(self.PASSES):
            gap = np.abs(np.roll(z, -1) - z)
            bad = np.nonzero(gap > MAND_GAP)[0]
            if not len(bad):
                break
            room = JULIA_CAP - len(theta)
            if room <= 0:
                break
            bad = bad[np.argsort(-gap[bad])][:room]   # worst gaps first
            nxt = (bad + 1) % len(theta)
            tn = np.where(theta[nxt] < theta[bad], theta[nxt] + 1.0,
                          theta[nxt])
            nt = ((theta[bad] + tn) * 0.5) % 1.0
            nz, nh, _ = _julia_backward(nt, g, c, switch,
                                        hist[:, bad], hist[:, nxt])
            # A point on the right branch lands between its neighbours; one
            # that lands farther from both than they are from each other
            # took the wrong root, and would draw a line across the figure.
            gp = gap[bad]
            ok = (np.abs(nz - z[bad]) < gp) & (np.abs(nz - z[nxt]) < gp)
            if not ok.any():
                break
            nt, nz, nh = nt[ok], nz[ok], nh[:, ok]
            theta = np.concatenate([theta, nt])
            z = np.concatenate([z, nz])
            hist = np.concatenate([hist, nh], axis=1)
            o = np.argsort(theta)
            theta, z, hist = theta[o], z[o], hist[:, o]
        # Thin where both neighbours are very close (odd indices only, so
        # never two in a row), for next frame — but never the uniform base
        # grid. The neighbour rule in _julia_backward needs at least base
        # density all the way in, wherever the final curve happens to be
        # crowded; thinning the base once let a whole run take the wrong
        # root and draw straight across the figure.
        gap = np.abs(np.roll(z, -1) - z)
        crowd = (gap < MAND_GAP * 0.3) & (np.roll(gap, 1) < MAND_GAP * 0.3)
        crowd &= (np.arange(len(z)) % 2 == 1)
        on_grid = np.abs(theta * JULIA_N0 - np.round(theta * JULIA_N0)) < 1e-9
        crowd &= ~on_grid
        self.theta = theta[~crowd] if len(theta) - crowd.sum() >= 256 \
            else theta
        self.key, self.z = key, z
        return z


def julia(n, p, zf, curve):
    """Julia equipotential. ratio A = depth, ratio B = the path c follows
    (JULIA_PATHS, cycled), morph = position along it. Zoom magnifies about
    the repelling fixed point beta, which lies on the Julia set, and
    deepens the line as it goes."""
    c = julia_c(p)
    u = (np.clip(float(p["ratio_a"]), 1.0, 12.0) - 1.0) / 11.0
    g = JULIA_G_TOP * (JULIA_G_MIN / JULIA_G_TOP) ** u
    zf = max(1.0, float(zf))
    g = max(g / zf, JULIA_G_MIN, JULIA_CRIT_MARGIN * _crit_level(c))
    z = curve.update(g, c)
    x = z.real / JULIA_SCALE
    y = z.imag / JULIA_SCALE
    if zf > 1.0 + 1e-6:
        b = 0.5 + np.sqrt(0.25 - c + 0j)            # beta fixed point
        x, y = _view(x, y, b.real / JULIA_SCALE, b.imag / JULIA_SCALE,
                     zf, ZOOM_MAX)
    return window_resample(x, y, n)
