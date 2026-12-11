"""
patterns.py — named parameter snapshots ("patterns"), persisted to a
plain JSON file next to the scripts. Hand-editable, easy to back up,
no dependencies. Writes are atomic (temp file + rename) so a crash
mid-save can't corrupt the bank.
"""

import json
import os
import threading


class PatternBank:
    """
    File format (v2): { "name": {"params": {...}, "midi_note": 38|null} }
    v1 files (flat param dicts) are migrated transparently on load.
    """

    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        self.patterns = {}
        self.learn_target = None   # pattern name awaiting a MIDI note
        try:
            with open(path) as f:
                data = json.load(f)
            if isinstance(data, dict):
                for k, v in data.items():
                    if isinstance(v, dict) and "params" in v:
                        self.patterns[k] = v
                    elif isinstance(v, dict):     # v1 migration
                        self.patterns[k] = {"params": v, "midi_note": None}
        except FileNotFoundError:
            pass
        except Exception as e:
            print(f"[bank] could not read {path}: {e} — starting empty")

    def names(self):
        # case-insensitive: plain sorted() is ASCII order, which puts
        # every capitalised name ahead of every lowercase one ("VU-1"
        # before "dotted orbit") and does not read as alphabetical.
        return sorted(self.patterns, key=str.lower)

    def save(self, name, params, ilda_file=None, extra=None):
        name = str(name).strip()[:32]
        if not name:
            return False
        with self._lock:
            note = self.patterns.get(name, {}).get("midi_note")
            entry = {
                "params": {k: float(v) for k, v in params.items()},
                "midi_note": note,
                "ilda_file": ilda_file or None,
            }
            # optional extras: text, text_style, pps, points, custom_points,
            # deform_seeds (any may be None)
            for k in ("text", "text_style", "pps", "points", "custom_points",
                      "deform_seeds"):
                v = (extra or {}).get(k)
                if v is not None and v != "":
                    entry[k] = v
            self.patterns[name] = entry
            self._write()
        print(f"[bank] saved pattern '{name}'")
        return True

    def load(self, name):
        entry = self.patterns.get(name)
        return entry["params"] if entry else None

    def entry(self, name):
        return self.patterns.get(name)

    def delete(self, name):
        with self._lock:
            if name not in self.patterns:
                return False
            del self.patterns[name]
            self._write()
        if self.learn_target == name:
            self.learn_target = None
        print(f"[bank] deleted pattern '{name}'")
        return True

    # ---- MIDI note bindings ----
    def bind(self, name, note):
        """Bind a note to a pattern (steals it from any other pattern).
        note=None clears the binding."""
        with self._lock:
            if name not in self.patterns:
                return False
            if note is not None:
                for other in self.patterns.values():
                    if other.get("midi_note") == note:
                        other["midi_note"] = None
            self.patterns[name]["midi_note"] = note
            self._write()
        print(f"[bank] '{name}' midi note -> {note}")
        return True

    def name_for_note(self, note):
        for n, e in self.patterns.items():
            if e.get("midi_note") == note:
                return n
        return None

    def apply_entry(self, name, engine, ilda_lib=None):
        """Load a pattern into the engine: params (snap or xfade), plus the
        ILDA file, text, and per-pattern PPS/points it was saved with."""
        entry = self.patterns.get(name)
        if not entry:
            return False
        f = entry.get("ilda_file")
        if f and ilda_lib:
            frames = ilda_lib.frames(f)
            if frames:
                engine.set_ilda(frames, f)
            else:
                print(f"[bank] pattern '{name}': ILDA file '{f}' unavailable")
        # text (only if the pattern carried it)
        if "text" in entry:
            engine.set_text(entry["text"], entry.get("text_style", 0))
        # custom polygon points (only if the pattern carried them)
        if "custom_points" in entry:
            engine.set_custom_points(entry["custom_points"])
            # Decay seeds belong to the outline they were placed on, so a
            # pattern with an outline brings its seeds — or none, rather
            # than inheriting whatever seeds the last shape had.
            engine.set_deform_seeds(entry.get("deform_seeds") or [])
        # per-pattern PPS/points overrides (None clears back to system)
        engine.pattern_pps = entry.get("pps")
        engine.pattern_points = entry.get("points")
        engine.apply_params(entry["params"])
        return True

    def bindings(self):
        return {n: e["midi_note"] for n, e in self.patterns.items()
                if e.get("midi_note") is not None}

    def _write(self):
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.patterns, f, indent=2, sort_keys=True)
        os.replace(tmp, self.path)
