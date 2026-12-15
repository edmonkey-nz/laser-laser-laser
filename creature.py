"""
creature.py — the `creature` shape: a jellyfish and an eel that swim.

Each is one closed outline, so the beam never jumps. What makes them read as
alive is that nothing trailing is animated directly. The body moves, and
everything behind it follows where the body was a moment ago: a point far
down a tentacle repeats what the rim did half a second earlier, and the eel's
back goes exactly where its head went.

`crea_kick` is the hook for music. On the jellyfish it squeezes the bell, and
squeezing the bell is what pushes it along; on the eel it is a burst of speed.

State is stepped by dt, like the fluid's, so pause freezes a creature where
it is. No project imports: shapes.py resamples the outline by arc length.
"""

import numpy as np

TWO_PI = 2.0 * np.pi

CREATURE_TYPES = ["jellyfish", "eel"]     # append only: the index is saved
# Where the jellyfish goes: holds its place, swims about inside the field, or
# swims in at one side and out at the other. Append only, same reason.
CREA_PATHS = ["stay", "roam", "cross"]
STAY, ROAM, CROSS = range(3)

MAX_DT = 0.05
EDGE = 0.94             # soft limit on the outline, in the unit field

# --- jellyfish
JELLY_HIST = 180        # samples of body history ...
JELLY_HDT = 1.0 / 60.0  # ... this far apart: three seconds
BEAT_MAX = 1.2          # strokes a second at full pace
GLIDE_PUSH = 1.25       # speed gained from one full squeeze when travelling
GLIDE_DRAG = 1.35       # ... and lost again, per second
BELL_R = 0.50           # the bell is never further than this from its centre

# --- eel
EEL_DS = 0.01           # spacing of the trail its head leaves
EEL_TRAIL = 260         # trail points kept: the longest body, and some over
EEL_W = 0.056           # half its thickness


def _smooth(u):
    u = np.clip(u, 0.0, 1.0)
    return u * u * (3.0 - 2.0 * u)


def _stroke(ph):
    """Bell contraction over one stroke: a quick squeeze, a slow opening."""
    return float(_smooth(ph / 0.22) if ph < 0.22
                 else 1.0 - _smooth((ph - 0.22) / 0.70))


def _turn_to(now, want):
    """The shortest way round from one heading to another."""
    return (want - now + np.pi) % TWO_PI - np.pi


def _keep_in(x, y, edge=(EDGE, EDGE)):
    """Ease the outline in from the edge of the field. tanh never reaches
    its limit, so no run of points is pressed flat onto the boundary."""
    def soft(v, edge):
        knee = edge - 0.14
        a = np.abs(v)
        return np.where(a > knee, np.sign(v) * (
            knee + 0.14 * np.tanh((a - knee) / 0.14)), v)
    return soft(x, edge[0]), soft(y, edge[1])


class Jellyfish:
    """Staying put, it bobs about the middle. Travelling, the same squeeze of
    the bell drives it forward along its own axis instead.

    `free` runs 0 to 1 between the two, so a change of path is swum, not
    jumped. The only jump is in CROSS, from one side to the other, and it
    happens when the whole animal is outside the field and dark.
    """

    def __init__(self):
        self.reset()

    def reset(self):
        self.t = 0.0
        self.ph = 0.0
        self.y = 0.0
        self.vy = 0.0
        self.c = 0.0
        self._acc = 0.0
        self.cs = 0.0
        self.free = 0.0
        self.off = np.zeros(2)      # how far it has travelled from the middle
        self.turn = 0.0             # ... and turned from upright
        self.v = 0.0                # speed along its own axis
        self.glide = 0.0            # the same, averaged over a stroke or two
        self.swum = 0.0
        self.side = 1.0             # CROSS: 1 swimming right, -1 left
        self.head = -1.15           # CROSS: the heading for this pass
        self.rng = np.random.default_rng(77)
        self.edge = np.array([EDGE, EDGE])
        # body history, newest first: x, y, lean, and the contraction as
        # the loose ends feel it
        self.hist = np.zeros((JELLY_HIST, 4))
        self.hist[:] = self._body()

    def _body(self):
        t = self.t
        x = 0.16 * np.sin(0.21 * t) + 0.07 * np.sin(0.53 * t)
        # leans into its own drift
        lean = -0.16 * np.cos(0.21 * t) - 0.10 * np.cos(0.53 * t)
        k = 1.0 - self.free
        return (x * k + self.off[0], self.y + self.off[1],
                lean * k + self.turn, self.cs)

    def _travel(self, dt, squeeze, path, reach):
        """Swim: thrust, steering, and where that leaves it."""
        # Distances are in units of the animal, so a small one has further to
        # go. It is quicker for its size, but not by as much.
        brisk = float(np.sqrt(max(1.0, min(reach))))
        self.v += GLIDE_PUSH * brisk * squeeze * self.free
        self.v *= np.exp(-dt * GLIDE_DRAG)
        self.glide += (self.v - self.glide) * (1.0 - np.exp(-dt * 1.2))
        step = self.v * dt
        self.swum += step
        # It steers by the distance it swims, so it never turns on the spot.
        if path == ROAM:
            room = np.maximum(np.asarray(reach) - BELL_R - 0.10, 0.12)
            at = self.off / room
            r = float(np.hypot(*at))
            home = float(np.arctan2(self.off[0], -self.off[1]))
            u = float(_smooth((r - 0.45) / 0.55))
            # wide curves where there is room, or a small one only circles
            # the middle
            k = float(np.clip(1.1 / room.min(), 0.15, 1.2))
            wander = 0.9 * k * (np.sin(0.8 * k * self.swum + 1.0)
                                + 0.6 * np.sin(1.9 * k * self.swum))
            want = (1.0 - u) * wander + u * 3.6 * k * float(
                np.clip(_turn_to(self.turn, home), -1.0, 1.0))
        else:
            want = 2.0 * float(np.clip(_turn_to(self.turn, self.head),
                                       -1.0, 1.0)) \
                + 0.45 * np.sin(1.7 * self.swum)
        self.turn += want * step
        self.off = self.off + step * np.array([-np.sin(self.turn),
                                               np.cos(self.turn)])

    def _settle(self, dt):
        """Back to the middle, upright."""
        self.v *= np.exp(-dt * 3.0)
        self.glide *= np.exp(-dt * 3.0)
        whole = self.turn - _turn_to(0.0, self.turn)
        if whole:
            # drop any full turns, from the history too, or it would unwind
            self.turn -= whole
            self.hist[:, 2] -= whole
        k = np.exp(-dt * 1.3)
        self.off = self.off * k
        self.turn *= k

    def _new_pass(self, reach, mid):
        """Off one side: come back in from it, at another height. Moves the
        history with it, as if it had been swimming in all along."""
        self.side = -self.side
        room = max(reach[1] - BELL_R - 0.05, 0.0)
        y0 = -0.8 * room * self.rng.random()
        y1 = 0.8 * room * self.rng.random()
        x0 = -self.side * (reach[0] + BELL_R)
        # heading for y1 at the far side: always level or rising, never down
        self.head = -self.side * float(np.arctan2(2.0 * reach[0], y1 - y0))
        self.turn = self.head
        self.off = np.array([x0 + mid[0], y0 + mid[1]])
        # Already under way, and fast enough to coast into view: with the
        # pace at 0 and no music it must not be left outside in the dark.
        self.v = max(self.v, 1.1)
        self.glide = max(self.glide, 0.5)
        body = self._body()
        back = np.arange(JELLY_HIST) * JELLY_HDT * self.glide
        self.hist[:, 0] = body[0] + back * np.sin(self.turn)
        self.hist[:, 1] = body[1] - back * np.cos(self.turn)
        self.hist[:, 2] = body[2]
        self._acc = 0.0

    def step(self, dt, p, reach=(1.0, 1.0)):
        path = int(round(p.get("crea_path", STAY))) % len(CREA_PATHS)
        pace = float(np.clip(p.get("crea_pace", 0.4), 0.0, 1.0))
        kick = float(np.clip(p.get("crea_kick", 0.0), 0.0, 1.0))
        self.t += dt
        self.ph = (self.ph + BEAT_MAX * pace * dt) % 1.0
        # the kick adds to whatever the stroke is doing, never past closed
        want = 1.0 - (1.0 - 0.85 * _stroke(self.ph)) * (1.0 - kick)
        # the bell has some weight: a jump in the kick takes a few frames
        c = self.c + (want - self.c) * (1.0 - np.exp(-dt * 16.0))
        squeeze = max(0.0, c - self.c)
        self.c = c
        self.cs += (c - self.cs) * (1.0 - np.exp(-dt * 5.0))
        # Each squeeze is a push; a spring brings it back to where it rests.
        # Any softer, and on a steady beat the pushes add up and hold it at
        # the top of its travel.
        self.vy += 0.95 * squeeze * (1.0 - self.free) \
            - (2.6 * self.vy + 9.0 * self.y) * dt
        self.y = float(np.clip(self.y + self.vy * dt, -0.22, 0.30))
        self.free += (float(path != STAY) - self.free) \
            * (1.0 - np.exp(-dt * 2.5))
        if path == STAY:
            self._settle(dt)
        else:
            self._travel(dt, squeeze, path, reach)
        # The soft edge: the unit field when it stays, the real one when it
        # roams, and out of the way altogether when it is crossing.
        edge = np.array([EDGE, EDGE]) if path == STAY else \
            np.asarray(reach) * EDGE + (3.0 if path == CROSS else 0.0)
        self.edge += (edge - self.edge) * (1.0 - np.exp(-dt * 2.5))
        self._acc += dt
        n = int(self._acc / JELLY_HDT)
        if n:
            self._acc -= n * JELLY_HDT
            n = min(n, JELLY_HIST - 1)
            old = self.hist[0].copy()
            new = np.array(self._body())
            self.hist[n:] = self.hist[:-n].copy()
            f = (np.arange(n, 0, -1) / n)[:, None]
            self.hist[:n] = old + (new - old) * f

    def _rim(self, ago, q):
        """Where the rim point q (-1 left .. 1 right) was, `ago` seconds
        back. Arrays in, arrays out."""
        k = np.clip(ago / JELLY_HDT, 0.0, JELLY_HIST - 1.001)
        i = k.astype(int)
        f = (k - i)[:, None]
        b = self.hist[i] * (1.0 - f) + self.hist[i + 1] * f
        # A hard kick closes the bell in three frames. Passed down a tentacle
        # as it is, that is a kink; water would round it off, so away from
        # the rim they follow the slower contraction.
        u = _smooth(ago / 0.30)
        w, h, th = self._bell(self.c * (1.0 - u) + b[:, 3] * u)
        rx = w * np.sin(th) * q
        # the near side of the rim, seen a little from below
        ry = h * np.cos(th) - 0.09 * np.sqrt(np.maximum(1.0 - q * q, 0.0))
        cl, sl = np.cos(b[:, 2]), np.sin(b[:, 2])
        return (b[:, 0] + rx * cl - ry * sl, b[:, 1] + rx * sl + ry * cl,
                b[:, 2])

    @staticmethod
    def _bell(c):
        """Width, height and how far round the rim curls, for contraction c."""
        return 0.48 - 0.14 * c, 0.34 + 0.11 * c, 1.62 + 0.42 * c

    def outline(self, p, reach=(1.0, 1.0), mid=(0.0, 0.0)):
        x, y = self._figure(p)
        if int(round(p.get("crea_path", STAY))) % len(CREA_PATHS) == CROSS:
            # All of it outside, and on its way out rather than in?
            gone = not ((np.abs(x - mid[0]) < reach[0])
                        & (np.abs(y - mid[1]) < reach[1])).any()
            ahead = (self.off - mid) @ np.array([-np.sin(self.turn),
                                         np.cos(self.turn)])
            if gone and ahead > 0.0:
                self._new_pass(reach, mid)
                x, y = self._figure(p)
        return x, y

    def _figure(self, p):
        count = int(round(np.clip(p.get("ratio_a", 5.0), 1.0, 12.0)))
        long = (float(np.clip(p.get("ratio_b", 6.0), 1.0, 12.0)) - 1.0) / 11.0
        length = 0.30 + 0.75 * long
        flow = float(np.clip(p.get("morph", 0.25), 0.0, 1.0))
        bx, by, lean, _cs = self._body()
        w, h, th = self._bell(self.c)
        cl, sl = np.cos(lean), np.sin(lean)

        # over the top, left rim to right
        a = np.linspace(-th, th, 72)
        x, y = w * np.sin(a), h * np.cos(a)
        xs = [bx + x * cl - y * sl]
        ys = [by + x * sl + y * cl]

        # Then back along the rim, right to left, down and up each tentacle.
        # All of it is looked up in one go: the rim pieces between tentacles
        # (R points each, no lag) and the tentacle midlines (M points each).
        R, M = 7, 40
        edge = np.linspace(0.94, -0.94, count + 1)
        q = 0.5 * (edge[:-1] + edge[1:])
        i = np.arange(count)
        # The middle ones are the mouth arms: thicker, shorter, ruffled.
        arm = (np.abs(q) < 0.36) & (count >= 3)
        ln = length * np.where(arm, 0.72, 1.0 - 0.16 * ((i * 7) % 4) / 3.0)
        fat = np.minimum(0.28 * (1.88 / count) * w,
                         np.where(arm, 0.085, 0.05))
        s = np.linspace(0.0, 1.0, M)
        v = np.linspace(0.0, 1.0, R + 2)[1:-1]
        q0 = np.append(1.0, q - fat / w)          # each rim piece, from ...
        q1 = np.append(q + fat / w, -1.0)         # ... and to
        lag = (0.35 + 0.55 * flow) * (0.6 + 0.4 * length)
        px, py, pl = self._rim(
            np.concatenate([np.zeros((count + 1) * R), np.tile(s * lag, count)]),
            np.concatenate([(q0[:, None] + (q1 - q0)[:, None] * v).ravel(),
                            np.repeat(q, M)]))
        cut = (count + 1) * R
        rimx, rimy = px[:cut].reshape(-1, R), py[:cut].reshape(-1, R)
        # the scallops, along the body's own axis once it is free to turn
        up = 0.10 * np.abs(q1 - q0)[:, None] * np.sin(np.pi * v)
        rimx = rimx - up * np.sin(self.free * lean)
        rimy = rimy + up * np.cos(self.free * lean)
        cx, cy = px[cut:].reshape(-1, M), py[cut:].reshape(-1, M)
        # a slow wave runs down each tentacle, wider toward the free end
        wave = (0.03 + 0.10 * flow) * s ** 1.3
        run = TWO_PI * (1.1 * s * (0.6 + length) - 0.42 * self.t)
        across = wave * np.sin(run + 1.9 * i[:, None]) + 0.06 * s * q[:, None]
        # How far each point hangs behind the rim. Travelling, the history
        # already leaves them behind by the distance swum, so that much comes
        # off, or the tentacles would stretch with speed.
        down = ln[:, None] * s
        down = down - np.minimum(self.free * self.glide * lag * s, 0.6 * down)
        ruffle = 1.0 + 0.45 * arm[:, None] * np.sin(
            TWO_PI * (4.0 * s - 0.6 * self.t) + i[:, None])
        wd = fat[:, None] * (1.0 - s) ** 0.75 * ruffle
        # They hang straight down when it stays, and behind it when it swims.
        hang = self.free * pl[cut:].reshape(-1, M)
        ch, sh = np.cos(hang), np.sin(hang)
        ax, ay = cx + (across + wd) * ch + down * sh, \
            cy + (across + wd) * sh - down * ch
        zx, zy = cx + (across - wd) * ch + down * sh, \
            cy + (across - wd) * sh - down * ch
        # rim piece, down one side, up the other, for every tentacle
        xs.append(np.hstack([rimx[:-1], ax, zx[:, ::-1]]).ravel())
        ys.append(np.hstack([rimy[:-1], ay, zy[:, ::-1]]).ravel())
        xs.append(rimx[-1])
        ys.append(rimy[-1])
        # sits higher the longer its tentacles, so the whole animal is centred
        y = np.concatenate(ys) + 0.26 * long * (1.0 - self.free)
        return _keep_in(np.concatenate(xs), y, self.edge)


class Eel:
    def __init__(self):
        self.reset()

    def reset(self):
        self.t = 0.0
        self.swum = 0.0
        self.burst = 0.0
        self.head = np.array([0.45, 0.0])
        self.dir = 0.5
        # where the head has been, newest first, EEL_DS apart
        back = np.arange(EEL_TRAIL) * EEL_DS
        self.trail = np.stack([0.45 * np.cos(-back / 0.45),
                               0.45 * np.sin(-back / 0.45)], axis=1)
        self.dir = 0.5 * np.pi

    def step(self, dt, p, reach=(1.0, 1.0)):
        pace = float(np.clip(p.get("crea_pace", 0.4), 0.0, 1.0))
        kick = float(np.clip(p.get("crea_kick", 0.0), 0.0, 1.0))
        roam = float(np.clip(p.get("morph", 0.25), 0.0, 1.0))
        self.t += dt
        # quick to dart, slower to settle
        rate = 14.0 if kick > self.burst else 2.5
        self.burst += (kick - self.burst) * (1.0 - np.exp(-dt * rate))
        speed = 0.95 * pace + 1.3 * self.burst
        if speed < 1e-4:
            return
        # Turning is per distance swum, not per second, so the path is the
        # same at any speed and a fast eel cannot double back on itself.
        tightest = 2.6 + 3.4 * roam
        s = self.swum
        want = tightest * 0.62 * (np.sin(1.31 * s) + 0.7 * np.sin(2.17 * s + 1)
                                  + 0.5 * np.sin(3.7 * s + 2)) / 1.4
        r = float(np.hypot(*self.head))
        if r > 0.50:
            # near the edge, turn for the middle, harder the closer it is
            home = np.arctan2(-self.head[1], -self.head[0])
            off = (home - self.dir + np.pi) % TWO_PI - np.pi
            u = float(_smooth((r - 0.50) / 0.28))
            want = (1 - u) * want + u * 7.0 * float(np.clip(off, -1.0, 1.0))
        step = speed * dt
        n = max(1, int(np.ceil(step / EEL_DS)))
        for _ in range(n):
            self.dir += want * step / n
            self.head = self.head + (step / n) * np.array(
                [np.cos(self.dir), np.sin(self.dir)])
        self.swum += step
        # add to the trail at even spacing
        d = self.head - self.trail[0]
        gap = float(np.hypot(*d))
        k = min(int(gap / EEL_DS), EEL_TRAIL - 1)
        if k:
            new = self.trail[0] + np.outer(np.arange(k, 0, -1)
                                           * EEL_DS / gap, d)
            self.trail = np.concatenate([new, self.trail[:-k]])

    def outline(self, p, reach=(1.0, 1.0), mid=(0.0, 0.0)):
        waves = 0.6 + 0.28 * (float(np.clip(p.get("ratio_a", 3.0),
                                            1.0, 12.0)) - 1.0)
        length = 0.7 + 0.15 * (float(np.clip(p.get("ratio_b", 6.0),
                                             1.0, 12.0)) - 1.0)
        # resample the trail from the head itself, so the body slides along
        # it smoothly instead of hopping from one trail point to the next
        px = np.append(self.head[0], self.trail[:, 0])
        py = np.append(self.head[1], self.trail[:, 1])
        cum = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(px),
                                                        np.diff(py)))])
        m = 110
        s = np.linspace(0.0, 1.0, m) ** 1.15      # finer at the head
        at = s * min(length, cum[-1])
        x, y = np.interp(at, cum, px), np.interp(at, cum, py)
        tx, ty = np.gradient(x), np.gradient(y)
        mag = np.maximum(np.hypot(tx, ty), 1e-9)
        nx, ny = -ty / mag, tx / mag
        # the swimming wave: runs tailward, grows toward the tail
        amp = (0.018 + 0.15 * s ** 1.2) * (1.0 + 0.5 * self.burst) \
            / (0.75 + 0.25 * waves)
        sway = amp * np.sin(TWO_PI * (waves * s - 1.1 * self.swum
                                      * waves / length - 0.25 * self.t))
        x, y = x + nx * sway, y + ny * sway
        tx, ty = np.gradient(x), np.gradient(y)
        mag = np.maximum(np.hypot(tx, ty), 1e-9)
        nx, ny = -ty / mag, tx / mag
        # blunt head, slight neck, long taper
        head = np.sqrt(np.clip(1.0 - (1.0 - np.minimum(s / 0.05, 1.0)) ** 2,
                               0.0, 1.0))
        body = EEL_W * head * (1.0 - s) ** 0.6 \
            * (1.0 - 0.22 * np.exp(-((s - 0.13) / 0.04) ** 2))
        # a rippling fin along the back and round the tail
        fin = EEL_W * 0.95 * _smooth((s - 0.16) / 0.12) \
            * _smooth((1.0 - s) / 0.06) \
            * (0.65 + 0.35 * np.sin(TWO_PI * (9.0 * s * length
                                              - 1.3 * self.t)))
        lx, ly = x + nx * (body + fin), y + ny * (body + fin)
        rx, ry = x - nx * body, y - ny * body
        return _keep_in(np.concatenate([lx, rx[::-1]]),
                        np.concatenate([ly, ry[::-1]]))


class CreatureTank:
    """One of each creature; only the chosen one moves."""

    def __init__(self):
        self.kinds = [Jellyfish(), Eel()]
        self._restart = False

    def restart(self):
        """Start over at the next frame. Only a flag, because a pattern load
        arrives on the web thread while the render thread is mid-step."""
        self._restart = True

    def outline(self, dt, p, reach=(1.0, 1.0), mid=(0.0, 0.0)):
        """Advance the chosen creature by dt and return its closed outline.

        `reach` is how far the projection field goes from the middle in x and
        y, measured in the creature's own units: 1 / size. A jellyfish that
        travels can then use the whole field however small it is drawn. `mid`
        is the middle of the field in the same units, which is not (0, 0)
        once the position faders have moved the picture."""
        reach = tuple(max(1.0, float(r)) for r in reach)
        if self._restart:
            self._restart = False
            for k in self.kinds:
                k.reset()
        k = self.kinds[int(round(p.get("crea_type", 0))) % len(self.kinds)]
        dt = float(np.clip(dt, 0.0, MAX_DT))
        if dt > 0.0:
            k.step(dt, p, reach)
        x, y = k.outline(p, reach, mid)
        if not (np.isfinite(x).all() and np.isfinite(y).all()):
            k.reset()
            x, y = k.outline(p, reach, mid)
        return x, y
