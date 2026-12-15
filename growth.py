"""
growth.py — the `growth` shape: one closed line that keeps getting longer.

Differential growth, the mechanism behind brain folds, lettuce edges and
some corals. The line has a rest length that grows with time. It may not come
closer to itself than one fold width, and it may not leave the dish, so the
extra length has nowhere to go but into folds.

It is a simulation, like the fluid: state stepped by dt, not a function of a
phase. Growing is reversible. Shorten the rest length and the folds pull
themselves out again, back to the small ring it started from, which is what
lets one fader run it both ways.

The figure is always exactly one closed curve. Nodes are added and removed
along it, but it is never cut or joined, so it never needs a blanked move.

No project imports: shapes.py resamples the result by arc length for the
galvos, as it does for the fluid.
"""

import numpy as np

TWO_PI = 2.0 * np.pi

GROW_LIFE = ["hold", "cycle"]      # append only: the index is saved
GROW_DISHES = ["round", "square", "heart", "star", "drawn"]     # the same
DRAWN = 4

R0 = 0.28              # radius of the ring it starts from
DISH_R = 0.90          # the soft edge of the dish
D_WIDE = 0.30          # fold width at ratio A 1 ...
D_FINE = 0.14          # ... and at 12
NODES_PER_FOLD = 5.0   # nodes per fold width: fewer and the bends kink
FILL = 0.78            # how much of the dish the folds may fill
FILL_SHAPED = 0.88     # more in a shaped one: the packing is what shows it
MAX_NODES = 1024
MAX_DT = 0.05          # longest step, whatever a stalled loop hands over
GROW_TIME = 9.0        # seconds from ring to full at full speed
HOLD_TIME = 2.5        # CYCLE: pause when full, before withering
REST_TIME = 0.6        # CYCLE: pause as a ring, before growing again
REBUILD = 4            # steps between neighbour-list rebuilds
FINGER = 0.40          # morph 0: inside narrower than the gaps by this much
LOBE = -0.15           # morph 1: the gaps are the narrower ones. Much past
                       # this the clefts are too tight for the nodes to see
STRAIN = 1.25          # most the line may be asked to exceed itself by
STIFF = 0.05           # per pass; the scheme is stable up to 1/8
DENSE = 1.0            # node spacing, in h, that takes the full push
SOLVE = 4              # stiffness and length passes per half step
SKIN = 0.35            # neighbour-list margin, in fold widths
SWELL = 0.34           # most the line may swell, as a part of the gap ...
SWELL_MAX = 0.075      # ... and in all, or it would leave the field
WALL_GRID = 97         # a shaped dish is a distance table this many square
WALL_SPAN = 1.15       # ... from minus this to this
WALL_SOFT = 0.09


def fold_width(ratio_a):
    t = (float(np.clip(ratio_a, 1.0, 12.0)) - 1.0) / 11.0
    return D_WIDE * (D_FINE / D_WIDE) ** t


def _next(a):
    out = np.empty_like(a)
    out[:-1] = a[1:]
    out[-1] = a[0]
    return out


def _prev(a):
    out = np.empty_like(a)
    out[1:] = a[:-1]
    out[0] = a[-1]
    return out


def _dish_outline(kind, drawn):
    """The corners of a shaped dish, or None for the round one."""
    if kind == "square":
        return np.array([[-1, -1], [1, -1], [1, 1], [-1, 1]]) * 0.84
    if kind == "heart":
        t = np.linspace(0, TWO_PI, 64, endpoint=False)
        x = 16.0 * np.sin(t) ** 3
        y = (13.0 * np.cos(t) - 5.0 * np.cos(2 * t) - 2.0 * np.cos(3 * t)
             - np.cos(4 * t))
        return np.stack([x / 17.6, (y + 2.5) / 16.4], axis=1)
    if kind == "star":
        a = 0.5 * np.pi + np.pi * np.arange(10) / 5.0
        r = np.where(np.arange(10) % 2, 0.52, 0.98)
        return np.stack([r * np.cos(a), r * np.sin(a) - 0.05], axis=1)
    if kind == "drawn" and len(drawn) >= 3:
        pts = np.array([[float(q[0]), float(q[1])] for q in drawn])
        if len(pts) > 160:         # more corners than the folds could show
            pts = pts[np.linspace(0, len(pts), 160, endpoint=False).astype(int)]
        return pts
    return None


class Walls:
    """A dish of any shape, as a table of distances to its edge (negative
    inside). Built once per shape; looking a node up is then four reads,
    however many corners the shape has."""

    def __init__(self, pts):
        g = np.linspace(-WALL_SPAN, WALL_SPAN, WALL_GRID)
        gx, gy = np.meshgrid(g, g)
        best = np.full(gx.shape, 1e9)
        inside = np.zeros(gx.shape, bool)
        for (ax, ay), (bx, by) in zip(pts, np.roll(pts, -1, axis=0)):
            ex, ey = bx - ax, by - ay
            u = np.clip(((gx - ax) * ex + (gy - ay) * ey)
                        / max(ex * ex + ey * ey, 1e-12), 0.0, 1.0)
            best = np.minimum(best, (gx - ax - u * ex) ** 2
                              + (gy - ay - u * ey) ** 2)
            if ay != by:           # even-odd, so a crossed outline still works
                inside ^= ((ay > gy) != (by > gy)) & (
                    gx < ax + (gy - ay) * ex / ey)
        sd = np.sqrt(best) * np.where(inside, -1.0, 1.0)
        # and never past the edge of the field
        sd = np.maximum(sd, np.maximum(np.abs(gx), np.abs(gy)) - 0.92)
        self.sd = sd
        cell = g[1] - g[0]
        self.gy, self.gx = np.gradient(sd, cell)
        k = np.unravel_index(np.argmin(sd), sd.shape)
        self.depth = float(-sd[k])          # room at the roomiest place ...
        self.mid = np.array([g[k[1]], g[k[0]]])       # ... which is here
        self.area = float((sd < 0.0).sum()) * cell * cell

    def _at(self, table, x, y):
        k = (WALL_GRID - 1) / (2.0 * WALL_SPAN)
        u = np.clip((x + WALL_SPAN) * k, 0.0, WALL_GRID - 1.001)
        v = np.clip((y + WALL_SPAN) * k, 0.0, WALL_GRID - 1.001)
        i, j = u.astype(int), v.astype(int)
        u, v = u - i, v - j
        return ((table[j, i] * (1 - u) + table[j, i + 1] * u) * (1 - v)
                + (table[j + 1, i] * (1 - u) + table[j + 1, i + 1] * u) * v)

    def near(self, x, y):
        """Is any of it against the edge?"""
        return float(self._at(self.sd, x, y).max()) > -0.5 * WALL_SOFT

    def hold(self, x, y):
        """Ease the nodes near the edge back inside it, as the round dish
        does: tanh, so none are pressed flat onto it."""
        d = self._at(self.sd, x, y) + WALL_SOFT
        out = d > 0.0
        if not out.any():
            return x, y
        gx, gy = self._at(self.gx, x, y), self._at(self.gy, x, y)
        g = np.maximum(np.hypot(gx, gy), 0.3)
        back = np.where(out, WALL_SOFT * np.tanh(np.maximum(d, 0.0)
                                                 / WALL_SOFT) - d, 0.0) / g
        return x + back * gx, y + back * gy


class GrowthField:
    """One growing loop. `step(dt, p)` advances it, `loop()` returns it."""

    def __init__(self, seed=4242):
        self._seed = seed
        self._restart = False
        self._dish = ("round", ())  # what `walls` was made from
        self.walls = None           # None: the round dish
        self.offset = 0.0           # how far the drawn line is swollen out
        self.reset()

    def restart(self):
        """Start over at the next step. Safe from any thread: a pattern load
        arrives on the web thread, and swapping the node arrays for shorter
        ones in the middle of a step would take the render loop down."""
        self._restart = True

    def reset(self):
        """Back to the starting ring. Deterministic, so a recalled pattern
        grows the same way each time."""
        self.rng = np.random.default_rng(self._seed)
        n = 64
        self.u = np.arange(n) / n          # material coordinate of each node
        t = TWO_PI * self.u
        # As big a ring as the dish has room for, at its roomiest place.
        self.r0 = R0 if self.walls is None else min(R0, 0.6 * self.walls.depth)
        self.mid = np.zeros(2) if self.walls is None else self.walls.mid
        self.area = np.pi * DISH_R ** 2 if self.walls is None \
            else self.walls.area
        r = np.full(n, self.r0)
        for k in range(2, 9):              # a ring with no flaw never folds
            r += self.r0 * 0.025 * self.rng.uniform(-1, 1) * np.cos(
                k * t + self.rng.uniform(0, TWO_PI))
        self.x = self.mid[0] + r * np.cos(t)
        self.y = self.mid[1] + r * np.sin(t)
        self.s = 0.0                       # how grown: 0 ring .. 1 full
        self.withering = False
        self.dir = 1.0                     # CYCLE: growing or withering
        self.wait = 0.0
        self.t = 0.0
        self.age = 0.0             # seconds since the last start
        self.count = 0
        self.arms = 1
        self.length = TWO_PI * self.r0  # rest length as of the last step
        self.relaxing = False       # easing back to a ring before starting over
        self._pi = self._pj = np.zeros(0, np.int64)
        self._pd = np.zeros(0)
        self._sway = self.rng.uniform(0, TWO_PI, 6)

    # ------------------------------------------------------------ material

    def _rest(self, length):
        """Rest length of each edge (node i to i+1)."""
        du = _next(self.u) - self.u
        du[-1] += 1.0
        return du * length

    def _remesh(self, edge, h):
        """Double the nodes when the edges have grown long, halve them when
        they are crowded. `edge` is the rest length of every edge: nodes are
        always evenly spaced along the line, so they all change together or
        not at all. Halving stops where the arms would no longer have the
        same number of nodes each, which is what keeps them matched."""
        n = len(self.u)
        if edge > 1.25 * h and 2 * n <= MAX_NODES:
            def between(a):
                out = np.empty(2 * n)
                out[0::2] = a
                out[1::2] = 0.5 * (a + _next(a))
                return out
            self.x, self.y = between(self.x), between(self.y)
        elif 2.0 * edge < 1.05 * h and n > 48 and n % (2 * self.arms) == 0:
            self.x, self.y = self.x[::2].copy(), self.y[::2].copy()
        else:
            return
        self.u = np.arange(len(self.x)) / len(self.x)

    def _neighbours(self, d, rest, finger):
        """Every pair of nodes that may come too close, and how close is too
        close for each. All pairs at once in float32: at 900 nodes that is
        about a millisecond, and it only happens every few steps.

        Two folds must stay one fold width apart. Two nodes on the same bend
        must be allowed closer, but only as close as they would sit on a
        half circle that wide. That second rule is a limit on curvature, and
        without it the growing length hides in tiny curls instead of folding.

        `finger` is how much narrower the inside of the figure is held than
        the gaps between its folds: above 0 gives coral fingers with space
        around them, below 0 fat lobes with tight clefts.
        """
        n = len(self.x)
        x = self.x.astype(np.float32)
        y = self.y.astype(np.float32)
        reach = np.float32(((1.0 + abs(finger)) * (1.0 + SKIN) * d) ** 2)
        dx = x[:, None] - x[None, :]
        dx *= dx
        dy = y[:, None] - y[None, :]
        dy *= dy
        dx += dy
        i, j = np.nonzero(dx < reach)
        sep = j - i
        ok = (sep >= 3) & (sep <= n - 3)
        i, j = i[ok], j[ok]
        cum = np.concatenate([[0.0], np.cumsum(rest)])
        arc = cum[j] - cum[i]
        arc = np.minimum(arc, cum[-1] - arc)
        # The nodes run anticlockwise, so the outward normal is the tangent
        # turned clockwise. A pair that looks inward from its first node
        # spans the figure; one that looks outward spans a gap.
        tx = _next(self.x) - _prev(self.x)
        ty = _next(self.y) - _prev(self.y)
        outward = ((self.x[j] - self.x[i]) * ty[i]
                   - (self.y[j] - self.y[i]) * tx[i]) > 0.0
        pd = d * np.where(outward, 1.0 + finger, 1.0 - finger)
        self._pi, self._pj = i, j
        self._pd = pd * np.sin(np.minimum(arc / pd, 0.5 * np.pi))

    def _crossed(self):
        """Has one fold gone through another? It should not, but a figure
        that has can only get worse: the spacing rule then holds the two
        folds crossed. Only pairs already close are worth testing."""
        i, j = self._pi, self._pj
        x, y = self.x, self.y
        nx, ny = _next(x), _next(y)
        ex, ey = nx - x, ny - y
        reach = 1.5 * float(np.hypot(ex, ey).max())
        near = np.hypot(x[i] - x[j], y[i] - y[j]) < reach
        i, j = i[near], j[near]
        if not len(i):
            return False
        a = ex[i] * (y[j] - y[i]) - ey[i] * (x[j] - x[i])
        b = ex[i] * (ny[j] - y[i]) - ey[i] * (nx[j] - x[i])
        c = ex[j] * (y[i] - y[j]) - ey[j] * (x[i] - x[j])
        e = ex[j] * (ny[i] - y[j]) - ey[j] * (nx[i] - x[j])
        return bool(((a * b < 0.0) & (c * e < 0.0)).any())

    def _set_dish(self, p, drawn):
        """Change dish, if it has changed. The old figure would not fit the
        new one, so it starts over."""
        kind = GROW_DISHES[int(round(p.get("grow_dish", 0)))
                           % len(GROW_DISHES)]
        key = (kind, tuple(map(tuple, drawn)) if kind == "drawn" else ())
        if key == self._dish:
            return
        self._dish = key
        pts = _dish_outline(kind, drawn)
        walls = Walls(pts) if pts is not None else None
        # nothing drawn, or too thin for a ring to start in: use the round one
        self.walls = walls if walls and walls.depth > 0.10 else None
        self.reset()

    def _drift(self, x, y, dt, a):
        x = x + dt * 0.035 * (np.sin(2.6 * y + 0.5 * self.t + a[0])
                              + np.sin(4.7 * y - 0.31 * self.t + a[1]))
        y = y + dt * 0.035 * (np.sin(2.6 * x + 0.43 * self.t + a[2])
                              + np.sin(4.7 * x - 0.37 * self.t + a[3]))
        return x, y

    def _seed_ring(self, arms):
        """Start over from the (nearly round) figure as it is, with this many
        arms: respaced to a node count that divides by them, so node i and
        node i + n/arms can be held to the same place on their own arms."""
        n = 2 * arms * int(np.ceil(32 / arms))
        px, py = np.append(self.x, self.x[0]), np.append(self.y, self.y[0])
        cum = np.concatenate([[0.0], np.cumsum(np.hypot(np.diff(px),
                                                        np.diff(py)))])
        at = cum[-1] * np.arange(n) / n
        x, y = np.interp(at, cum, px), np.interp(at, cum, py)
        self.u = np.arange(n) / n
        # a ring with no flaw never folds; these flaws repeat on every arm
        f = np.ones(n)
        for k in ((2, 3, 4, 5, 6, 7) if arms == 1 else (arms, 2 * arms)):
            f += 0.02 * np.cos(TWO_PI * k * self.u
                               + self.rng.uniform(0, TWO_PI))
        self.x = self.mid[0] + (x - self.mid[0]) * f
        self.y = self.mid[1] + (y - self.mid[1]) * f
        self.arms = arms
        self.age = 0.0
        # The neighbour list names nodes by number, and the numbers have just
        # changed. Rebuild it on this step, not at the next one due: until
        # then it points at the wrong nodes, or past the end of the arrays.
        self.count = 0

    def _symmetrise(self, x, y, dt):
        """Hold every arm to the average arm. The node count always divides
        by the arm count: edges share one rest length, so _remesh splits all
        of them or none. Eased in over the first moments after a start, when
        the ring it starts from is not yet quite round."""
        k = self.arms
        n = len(x)
        if k < 2 or n % k:
            return x, y
        z = (x + 1j * y).reshape(k, n // k)
        turn = np.exp(1j * TWO_PI * np.arange(k) / k)[:, None]
        mean = (z / turn).mean(axis=0)
        ease = min(1.0, dt * 6.0 + max(0.0, self.age - 0.8))
        z = (z + ease * (mean * turn - z)).ravel()
        return z.real, z.imag

    def _apart(self, x, y, dense):
        """Push every pair that is too close part of the way apart. `dense`
        is the node spacing over the usual one. Nodes twice as close have
        twice as many neighbours pushing, and at full strength each would be
        thrown clean through the next fold: it happened in the few steps
        after _remesh doubled them."""
        i, j, pd = self._pi, self._pj, self._pd
        if not len(i):
            return x, y
        dx = x[i] - x[j]
        dy = y[i] - y[j]
        r2 = dx * dx + dy * dy
        c = r2 < pd * pd
        if not c.any():
            return x, y
        i, j, dx, dy, pd = i[c], j[c], dx[c], dy[c], pd[c]
        r = np.sqrt(np.maximum(r2[c], 1e-10))
        push = 0.16 * min(1.0, dense) * (pd - r) / r
        fx, fy = push * dx, push * dy
        n = len(x)
        return (x + np.bincount(i, fx, n) - np.bincount(j, fx, n),
                y + np.bincount(i, fy, n) - np.bincount(j, fy, n))

    @staticmethod
    def _solve(x, y, rest, ring, regain):
        """Stiffness and length, solved together. Stiffness is fourth order,
        so it rounds the bends without shrinking the figure; every edge is
        also pulled toward its rest length. Interleaved because they
        disagree: run one after the other and the last one wins, which is
        either a kinked line or one that cannot grow."""
        for _ in range(SOLVE):
            lx = _next(x) + _prev(x) - 2.0 * x
            ly = _next(y) + _prev(y) - 2.0 * y
            x = (x + ring * lx) * regain
            y = (y + ring * ly) * regain
            x = x - STIFF * (_next(lx) + _prev(lx) - 2.0 * lx)
            y = y - STIFF * (_next(ly) + _prev(ly) - 2.0 * ly)
            ex = _next(x) - x
            ey = _next(y) - y
            el = np.sqrt(ex * ex + ey * ey) + 1e-9
            k = np.maximum(0.30 * (el - rest) / el, -0.30)
            ex *= k
            ey *= k
            x = x + ex - _prev(ex)
            y = y + ey - _prev(ey)
        return x, y

    # ---------------------------------------------------------------- step

    def _advance(self, dt, p):
        rate = (float(p.get("grow_rate", 0.65)) - 0.5) * 2.0
        cycle = int(round(p.get("grow_life", 1))) % len(GROW_LIFE) == 1
        if not cycle:
            self.dir, self.wait = 1.0, 0.0
        if self.wait > 0.0:
            self.wait -= dt * max(abs(rate), 0.1)
            return
        self.s += self.dir * rate * dt / GROW_TIME
        if self.s >= 1.0:
            self.s = 1.0
            if cycle and self.dir * rate > 0:
                self.dir, self.wait = -self.dir, HOLD_TIME
        elif self.s <= 0.0:
            self.s = 0.0
            if cycle and self.dir * rate < 0:
                self.dir, self.wait = -self.dir, REST_TIME

    def step(self, dt, p, drawn=()):
        """ratio_a = how fine the folds are, ratio_b = its symmetry
        (1 = none), morph = coral fingers to fat lobes, grow_rate =
        speed (0.5 stopped, below it withers), grow_dish = what it grows in
        (`drawn` is the outline for the last of them), grow_swell = how fat
        it is drawn, grow_drift = how much it stirs, grow_seed = which of many
        growths. dt = 0 (pause) does nothing.
        """
        self._set_dish(p, drawn)
        seed = 4242 + int(round(p.get("grow_seed", 0.0)))
        if seed != self._seed:
            self._seed = seed
            self._restart = True
        if self._restart:
            self._restart = False
            self.reset()
        dt = float(np.clip(dt, 0.0, MAX_DT))
        if dt <= 0.0:
            return
        self.t += dt
        s0 = self.s
        self._advance(dt, p)
        if self.s != s0:
            self.withering = self.s < s0
        d = fold_width(p.get("ratio_a", 3.0))
        # only a round dish is the same from every arm
        arms = 1 if self.walls is not None else \
            int(round(np.clip(p.get("ratio_b", 1.0), 1.0, 12.0)))
        if arms != self.arms:
            self.relaxing = True
        morph = float(np.clip(p.get("morph", 0.25), 0.0, 1.0))
        finger = FINGER + (LOBE - FINGER) * morph
        self.offset = float(np.clip(p.get("grow_swell", 0.0), 0.0, 1.0)) \
            * min(SWELL * (1.0 + finger) * d, SWELL_MAX)
        h = d / NODES_PER_FOLD
        l0 = TWO_PI * self.r0
        fill = FILL if self.walls is None else FILL_SHAPED
        l1 = max(l0, min(fill * self.area / d, MAX_NODES * h))
        length = l0 * (l1 / l0) ** self.s
        # Back-pressure: never ask for much more line than is really there.
        # A packed figure resists, and forcing it is what pushes one fold
        # through another.
        ex = _next(self.x) - self.x
        ey = _next(self.y) - self.y
        have = float(np.sqrt(ex * ex + ey * ey).sum())
        length = min(length, STRAIN * have)
        if self.relaxing:
            length = min(length, 0.96 * have)
            if have < 1.25 * l0:
                self.relaxing = False
                self.s = 0.0
                self._seed_ring(arms)

        if self.count % REBUILD == 0:
            self._remesh(length / len(self.u), h)
            self._neighbours(d, self._rest(length), finger)
            if not self.relaxing and self._crossed():
                self.relaxing = True
        self.count += 1
        rest = self._rest(length)

        x, y = self.x, self.y
        x0, y0 = x.copy(), y.copy()

        # A slow drift, so a full or stopped growth still breathes.
        a = self._sway
        stir = 2.0 * float(np.clip(p.get("grow_drift", 0.5), 0.0, 1.0)) * dt
        if self.arms > 1:
            # for a symmetric figure: the same, as a slow twist
            tw = stir * 0.10 * (np.sin(3.1 * np.hypot(x, y) - 0.5 * self.t)
                              + np.sin(5.3 * np.hypot(x, y) + 0.31 * self.t))
            x, y = x - tw * y, y + tw * x
        else:
            x, y = self._drift(x, y, stir, a)
        # Spread the whole figure as the line lengthens: area goes with
        # length. Left to the spacing rule alone, new area has to be shoved
        # out from the middle fold by fold, and a fine pattern jams there
        # until one fold goes through another. Once it fills the dish this
        # stops, and the extra line packs into the corners.
        spread = (length / self.length) ** 0.5
        self.length = length
        walls = self.walls
        if spread > 1.0 and (walls.near(x, y) if walls else
                             np.hypot(x, y).max() > 0.95 * DISH_R):
            spread = 1.0
        # A shaped dish has corners to be pushed into, so no pull back there.
        pull = spread * (1.0 if walls else 1.0 - 0.10 * dt)
        mx, my = self.mid
        x = mx + (x - mx) * pull
        y = my + (y - my) * pull

        # nearly withered, plain smoothing takes over and rounds it to a ring
        ring = 0.20 if self.relaxing else \
            0.20 * (1.0 - self.s) ** (6 if self.withering else 30)
        # smoothing shrinks a ring by exactly this much; give it back
        regain = 1.0 if self.relaxing else \
            1.0 / (1.0 - ring * (TWO_PI / len(x)) ** 2)
        dense = rest[0] / (DENSE * h)
        for _ in range(2):
            if not self.relaxing:
                x, y = self._apart(x, y, dense)
            x, y = self._solve(x - mx, y - my, rest, ring, regain)
            x, y = x + mx, y + my

        self.age += dt
        x, y = self._symmetrise(x, y, dt)

        # No node moves more than part of a fold in one step, so one fold
        # cannot jump through the next.
        mx, my = x - x0, y - y0
        m = np.sqrt(mx * mx + my * my)
        lim = 0.22 * d
        f = np.minimum(1.0, lim / np.maximum(m, 1e-9))
        x, y = x0 + mx * f, y0 + my * f

        # The dish: tanh never reaches its limit, so no run of points is
        # pressed flat onto the edge.
        if walls:
            x, y = walls.hold(x, y)
        r = np.hypot(x, y) if walls is None else np.zeros(len(x))
        soft = 0.12
        knee = DISH_R - soft
        out = r > knee
        if out.any():
            sat = knee + soft * np.tanh((r - knee) / soft)
            f = np.where(out, sat / np.maximum(r, 1e-9), 1.0)
            x, y = x * f, y * f

        self.x, self.y = x, y
        if not (np.isfinite(x).all() and np.isfinite(y).all()):
            self.reset()

    def loop(self):
        """The loop as a closed polyline, corners cut once (Chaikin): the
        simulation's nodes are too far apart to draw straight between."""
        nx, ny = _next(self.x), _next(self.y)
        x = np.empty(2 * len(nx))
        y = np.empty(2 * len(ny))
        x[0::2] = 0.75 * self.x + 0.25 * nx
        x[1::2] = 0.25 * self.x + 0.75 * nx
        y[0::2] = 0.75 * self.y + 0.25 * ny
        y[1::2] = 0.25 * self.y + 0.75 * ny
        if self.offset > 1e-4:
            # Swollen: the line moved outward, so every fold fattens and the
            # gaps narrow. Only in what is drawn. The growth never sees it,
            # which is why it can follow a beat and leave no mark.
            tx, ty = _next(x) - _prev(x), _next(y) - _prev(y)
            for _ in range(2):      # eased along the line: no jagged normals
                tx = 0.25 * (_next(tx) + _prev(tx)) + 0.5 * tx
                ty = 0.25 * (_next(ty) + _prev(ty)) + 0.5 * ty
            m = np.maximum(np.hypot(tx, ty), 1e-9)
            # At the bottom of a cleft, moving out means moving inward on a
            # bend: past its radius the line would turn inside out.
            px, py = _prev(tx), _prev(ty)
            bend = (px * ty - py * tx) / (m * _prev(m))      # < 0 in a cleft
            off = np.minimum(self.offset, 0.85 * 0.5 * m
                             / np.maximum(-bend, 1e-6))
            for _ in range(3):
                off = np.minimum(off, 0.25 * (_next(off) + _prev(off))
                                 + 0.5 * off)
            x, y = x + off * ty / m, y - off * tx / m
        return x, y
