"""
perfstats.py — render-loop timing for the Performance panel.

The render loop stamps each stage of a frame; once a second the totals are
folded into a plain dict (`snapshot`) that the web thread reads and ships in
the state message. The render thread is the only writer and it replaces the
dict whole, so the reader never sees a half-built one and no lock is needed.

What is measured, per frame:

  render  engine.frame() alone — the shape, its effects and modulation
  work    everything the loop does before handing the frame to the output:
          render, mask, mono, preview, web publish, orientation and geometry.
          Above the frame budget (points / pps) the loop cannot keep up:
          the DAC runs dry between frames, or the loop's frame rate drops.
  wait    time spent inside out.write(). On the Helios this is the device
          pacing the loop (good: it means there was spare time); on the
          network and null outputs it is a slot swap and stays near zero.

`late` counts frames whose work went over budget. `worst` is the largest
work time since the last reset, so a stutter between two glances still shows.
"""

import os
import time

import numpy as np

WINDOW = 1.0          # seconds per snapshot
CPU_CAP_EVERY = 10.0  # seconds between cpufreq reads (Linux only)


def _cpu_cap():
    """(capped_ghz, full_ghz) when any core's ceiling is below its maximum,
    else None. Linux cpufreq only; anything else returns None. A capped
    core halves every timing this panel shows, so it is worth saying."""
    base = "/sys/devices/system/cpu"
    try:
        cpus = [d for d in os.listdir(base)
                if d.startswith("cpu") and d[3:].isdigit()]
    except OSError:
        return None
    low, full = None, None
    for d in cpus:
        try:
            with open(f"{base}/{d}/cpufreq/scaling_max_freq") as f:
                cap = int(f.read())
            with open(f"{base}/{d}/cpufreq/cpuinfo_max_freq") as f:
                mx = int(f.read())
        except (OSError, ValueError):
            continue
        full = mx if full is None else max(full, mx)
        low = cap if low is None else min(low, cap)
    if low is None or full is None or low >= full * 0.98:
        return None
    return round(low / 1e6, 2), round(full / 1e6, 2)


class PerfStats:
    def __init__(self):
        self.snapshot = {}
        self._reset = False
        self._worst = 0.0
        self._late_total = 0
        self._drops_total = 0
        self._cap = None
        self._cap_t = -CPU_CAP_EVERY
        self._new_window(time.monotonic())

    def _new_window(self, now):
        self._t0 = now
        self._cpu0 = time.process_time()
        self._n = 0
        self._pts = 0
        self._lit = 0
        self._render = 0.0
        self._render_pk = 0.0
        self._work = 0.0
        self._work_pk = 0.0
        self._wait = 0.0
        self._late = 0

    def reset(self):
        """Clear the since-reset counters. Called from the web thread, so it
        only raises a flag; the render thread does the clearing."""
        self._reset = True

    def frame(self, frame, render_s, work_s, wait_s, budget_s, ok):
        """Record one frame. `frame` is the shared (pre-orientation) frame;
        `ok` is out.write()'s return."""
        if self._reset:
            self._reset = False
            self._worst = 0.0
            self._late_total = 0
            self._drops_total = 0
        n = len(frame)
        self._n += 1
        self._pts += n
        if n:
            self._lit += int(np.count_nonzero(frame[:, 2:5].max(axis=1)))
        self._render += render_s
        self._render_pk = max(self._render_pk, render_s)
        self._work += work_s
        self._work_pk = max(self._work_pk, work_s)
        self._wait += wait_s
        self._worst = max(self._worst, work_s)
        if work_s > budget_s:
            self._late += 1
            self._late_total += 1
        if not ok:
            self._drops_total += 1

    def tick(self, now, points, pps, out, pattern_override):
        """Fold the window into a snapshot once a second."""
        span = now - self._t0
        if span < WINDOW or not self._n:
            return
        if now - self._cap_t >= CPU_CAP_EVERY:
            self._cap_t = now
            self._cap = _cpu_cap()
        n = self._n
        budget = points / max(pps, 1000)
        work = self._work / n
        snap = {
            "points": points,
            "pps": pps,
            "override": bool(pattern_override),
            "fps": round(n / span, 1),
            "fps_target": round(1.0 / budget, 1),
            "pps_out": int(self._pts / span),
            "budget_ms": round(budget * 1000, 2),
            "render_ms": round(self._render / n * 1000, 2),
            "render_pk": round(self._render_pk * 1000, 2),
            "work_ms": round(work * 1000, 2),
            "work_pk": round(self._work_pk * 1000, 2),
            "wait_ms": round(self._wait / n * 1000, 2),
            "load": round(work / budget, 3),
            "lit": round(self._lit / max(self._pts, 1), 3),
            "late": self._late,
            "late_total": self._late_total,
            "drops": self._drops_total,
            "worst_ms": round(self._worst * 1000, 2),
            "cpu": round((time.process_time() - self._cpu0) / span, 3),
            "cpu_cap": self._cap,
            "device": out.name,
            "paced": bool(out.paces_loop),
        }
        # the LaserCube keeps its own counters; other backends have none
        st = getattr(out.backend, "stats", None)
        if isinstance(st, dict):
            snap["net"] = {k: st.get(k, 0) for k in
                           ("sent", "dropped", "errors", "buffer_free")}
        self.snapshot = snap
        self._new_window(now)
