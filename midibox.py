"""
midibox.py — the 16-knob USB MIDI knob box (USB name "magic-midi-box").

The box is a plain USB MIDI controller with a screen that shows a label and
a value for every knob. This module is the host side of its protocol: which
CCs mean what, the SysEx it sends and accepts, the default layout, and the
BoxLink that keeps the box's labels and values in step with the engine.
The protocol and the behaviour around it are written up in docs/MIDIBOX.md.

Wire format (channels are 0-15 on the wire, people count 1-16):

  knob k (0-15) turned, bank b (0-3)   ch b      CC 20+k   absolute 0-127
  knob k pushed, bank b                ch b      CC 36+k   127 press, 0 release
  switch i (0-7), any bank             ch 15     CC 52+i   127 on, 0 off

  SysEx  F0 7D 4D 4D <cmd> <payload> F7   (7D = non-commercial ID, 4D 4D = "MM")
    01 LABEL      host -> box   ch, cc, 0-12 ASCII bytes (empty = clear)
    02 CLEAR_ALL  host -> box
    10 HELLO      box -> host   proto, fw_major, fw_minor: "send everything"

  Value echo: host -> box, the same CC on the same channel, 0-127.

Slots are named for people, and stored that way in settings.json so the
file stays hand-editable: "b2k5" is bank 2 knob 5, "sw3" is switch 3, all
1-based. A push is not a slot of its own: it resets its knob's parameter.

Nothing here touches the laser path. The box can only ever send the CCs
above and HELLO, and what a CC may change is limited to the allowlist the
caller passes in (laserx3.PARAM_RANGES plus ACTION_KEYS), which has no way
to arm the laser or move the brightness ceiling (docs/SAFETY.md).
"""

import re
import threading
import time

BOX_NAME = "magic-midi-box"          # USB product string; match as substring

SYSEX_HEADER = (0x7D, 0x4D, 0x4D)
CMD_LABEL, CMD_CLEAR_ALL, CMD_HELLO = 0x01, 0x02, 0x10
LABEL_MAX = 12

BANKS, KNOBS, SWITCHES = 4, 16, 8
KNOB_CH0 = 0          # wire channel of bank 1 (people's channel 1)
KNOB_CC0 = 20         # knob 1's turn CC
PUSH_CC0 = 36         # knob 1's push CC
SWITCH_CH = 15        # wire channel of the switches (people's channel 16)
SWITCH_CC0 = 52       # switch 1's CC

KNOB_SLOTS = tuple(f"b{b + 1}k{k + 1}" for b in range(BANKS)
                   for k in range(KNOBS))
SWITCH_SLOTS = tuple(f"sw{i + 1}" for i in range(SWITCHES))
ALL_SLOTS = KNOB_SLOTS + SWITCH_SLOTS

# Echo at most this often per control (the box asks for ~30/s at most).
ECHO_HZ = 25

# Four banks by theme, then the eight switches. Every knob bank is 16 wide
# so a bank is one glance at the box's screen. Bank 4's last knob is free.
DEFAULT_LAYOUT = {}
for _b, _keys in enumerate((
    # 1: the figure itself
    ("shape", "ratio_a", "ratio_b", "morph", "size", "size_y", "spin",
     "rotate", "pos_x", "pos_y", "wave_type", "prim3d", "dotify",
     "frac_type", "frac_zoom", "frac_dive"),
    # 2: colour, audio and the effects stage
    ("hue", "hue_cycle", "brightness", "mono", "audio_amt", "audio_off",
     "ilda_rate", "scope_mode", "warp_amt", "warp_freq", "warp_speed",
     "tilt_x", "tilt_y", "tumble", "persp", "chase_amt"),
    # 3: copies and movement
    ("dup_count", "dup_spread", "dup_scale", "dup_spin", "dup_mirror_x",
     "dup_mirror_y", "sweep_x", "sweep_x_speed", "sweep_y", "sweep_y_speed",
     "flip_x", "flip_y", "chase_speed", "ilda_mode", "vec_thresh",
     "vec_detail"),
    # 4: modulation: oscillator, audio routing, decay
    ("lfo_rate", "lfo_depth", "lfo_dropoff", "lfo_target", "lfo_wave",
     "lfo_uni", "aud_bass_dest", "aud_mid_dest", "aud_high_dest",
     "def_mode", "def_amt", "def_spread", "def_speed", "def_life",
     "def_audio", None),
)):
    for _k, _key in enumerate(_keys):
        if _key:
            DEFAULT_LAYOUT[f"b{_b + 1}k{_k + 1}"] = _key
DEFAULT_LAYOUT.update({
    "sw1": "act_blank", "sw2": "act_pause", "sw3": "act_stop_spin",
    "sw4": "act_disarm", "sw5": "act_def_seed", "sw6": "act_def_heal",
    "sw7": "mono", "sw8": "act_xfade",
})

# What the box's tiles say: 12 characters at most, plain ASCII.
SHORT_LABELS = {
    "shape": "shape", "ratio_a": "ratio A", "ratio_b": "ratio B",
    "morph": "morph", "spin": "spin", "rotate": "rotate",
    "size": "size x", "size_y": "size y", "size_link": "size link",
    "hue": "hue", "hue_cycle": "hue cycle", "brightness": "brightness",
    "dotify": "dotify", "mono": "mono", "flip_x": "flip X",
    "flip_y": "flip Y", "audio_amt": "audio amt", "audio_off": "audio stop",
    "pos_x": "x pos", "pos_y": "y pos", "sweep": "sweep",
    "sweep_speed": "sweep speed", "sweep_x": "sweep X", "sweep_y": "sweep Y",
    "sweep_x_speed": "X speed", "sweep_y_speed": "Y speed",
    "dup_count": "copies", "dup_spread": "spread", "dup_scale": "falloff",
    "dup_spin": "orbit", "dup_mirror_x": "mirror X", "dup_mirror_y": "mirror Y",
    "ilda_rate": "ilda rate", "ilda_mode": "ilda mode",
    "scope_mode": "scope mode", "wave_type": "wave type", "prim3d": "3d solid",
    "vec_bright": "vec bright", "vec_contrast": "vec contrast",
    "vec_thresh": "vec thresh", "vec_detail": "vec detail",
    "lfo_target": "lfo target", "lfo_wave": "lfo wave", "lfo_rate": "lfo rate",
    "lfo_depth": "lfo depth", "lfo_dropoff": "lfo dropoff",
    "lfo_uni": "lfo unipol", "aud_bass_dest": "bass dest",
    "aud_mid_dest": "mid dest", "aud_high_dest": "high dest",
    "frac_type": "fractal", "frac_zoom": "frac zoom", "frac_dive": "frac dive",
    "crea_type": "creature", "crea_pace": "swim pace", "crea_kick": "kick",
    "crea_path": "swim path",
    "grow_rate": "grow rate", "grow_life": "grow cycle",
    "grow_dish": "grow dish", "grow_swell": "grow swell",
    "grow_drift": "grow drift", "act_grow_seed": "new growth",
    "def_mode": "decay mode", "def_amt": "decay amt",
    "def_spread": "decay spread", "def_speed": "decay speed",
    "def_life": "decay life", "def_audio": "decay hits",
    "warp_amt": "ripple", "warp_freq": "ripples", "warp_speed": "ripple spd",
    "tilt_x": "tilt X", "tilt_y": "tilt Y", "tumble": "tumble",
    "persp": "perspective", "chase_amt": "comet", "chase_speed": "comet spd",
    "act_pause": "pause", "act_stop_spin": "stop spin", "act_blank": "blank",
    "act_disarm": "DISARM", "act_def_seed": "decay seed",
    "act_def_heal": "decay heal", "act_xfade": "xfade",
}


def is_box(port_name):
    return bool(port_name) and BOX_NAME in port_name.lower()


def short_label(key):
    return SHORT_LABELS.get(key, key)[:LABEL_MAX]


def slot_kind(slot):
    return "switch" if slot.startswith("sw") else "knob"


def slot_wire(slot):
    """Slot name -> (wire channel 0-15, CC)."""
    m = re.fullmatch(r"b(\d+)k(\d+)", slot)
    if m:
        return KNOB_CH0 + int(m.group(1)) - 1, KNOB_CC0 + int(m.group(2)) - 1
    return SWITCH_CH, SWITCH_CC0 + int(slot[2:]) - 1


def classify(channel, control):
    """A CC from the box -> ("knob"|"push"|"switch", slot), or None.
    A push names the slot of the knob it belongs to."""
    if channel == SWITCH_CH and SWITCH_CC0 <= control < SWITCH_CC0 + SWITCHES:
        return "switch", f"sw{control - SWITCH_CC0 + 1}"
    bank = channel - KNOB_CH0
    if 0 <= bank < BANKS:
        if KNOB_CC0 <= control < KNOB_CC0 + KNOBS:
            return "knob", f"b{bank + 1}k{control - KNOB_CC0 + 1}"
        if PUSH_CC0 <= control < PUSH_CC0 + KNOBS:
            return "push", f"b{bank + 1}k{control - PUSH_CC0 + 1}"
    return None


# ---- the layout: defaults overlaid with the user's learned changes ----
#
# settings.json keeps only the differences from DEFAULT_LAYOUT, as
# {slot: key}; "" means "this slot is deliberately empty". Keeping only the
# differences means a future release can improve the default layout and
# everyone who hasn't changed a slot gets the improvement.

def effective(overrides, allowed):
    """{slot: key} for every mapped slot. Keys outside `allowed` (a
    hand-edited settings.json, or a param a later release removed) are
    dropped here, so they can never reach the engine."""
    m = dict(DEFAULT_LAYOUT)
    for slot, key in (overrides or {}).items():
        if slot in ALL_SLOTS:
            m[slot] = key
    return {s: k for s, k in m.items() if k and k in allowed}


def _tidy(overrides):
    return {s: k for s, k in overrides.items()
            if s in ALL_SLOTS and DEFAULT_LAYOUT.get(s, "") != k}


def bind(overrides, slot, key, allowed):
    """Put `key` on `slot`. A parameter lives on at most one knob and one
    switch, so it leaves any other slot of the same kind; whatever the
    slot held before loses its box binding."""
    o = dict(overrides or {})
    kind = slot_kind(slot)
    for s, k in effective(o, allowed).items():
        if k == key and s != slot and slot_kind(s) == kind:
            o[s] = ""
    o[slot] = key
    return _tidy(o)


def unbind(overrides, key):
    """× in the mapping table: back to the default layout for this key.
    Its learned slots are dropped, and its default slots come back if they
    were only vacated, not given to another parameter."""
    o = {s: k for s, k in (overrides or {}).items() if k != key}
    for s, k in DEFAULT_LAYOUT.items():
        if k == key and o.get(s) == "":
            del o[s]
    return _tidy(o)


def changed_keys(emap, allowed):
    """Keys whose slots in the effective map differ from the default."""
    dflt, now = {}, {}
    for s, k in effective({}, allowed).items():
        dflt.setdefault(k, set()).add(s)
    for s, k in emap.items():
        now.setdefault(k, set()).add(s)
    return sorted(k for k in set(dflt) | set(now)
                  if dflt.get(k) != now.get(k))


# ---- values ----

def to_cc(value, lo, hi):
    if hi <= lo:
        return 0
    v = int(round((float(value) - lo) / (hi - lo) * 127.0))
    return 0 if v < 0 else 127 if v > 127 else v


def from_cc(value, lo, hi):
    return lo + (value / 127.0) * (hi - lo)


# ---- SysEx (mido adds F0/F7 itself, so these are the bytes between) ----

def label_data(slot, name):
    ch, cc = slot_wire(slot)
    text = [b if 0x20 <= b <= 0x7E else 0x3F
            for b in name.encode("ascii", "replace")[:LABEL_MAX]]
    return list(SYSEX_HEADER) + [CMD_LABEL, ch, cc] + text


def clear_all_data():
    return list(SYSEX_HEADER) + [CMD_CLEAR_ALL]


def parse_hello(data):
    """SysEx data bytes -> (proto, fw_major, fw_minor) for a HELLO, else
    None. A short HELLO still counts: it is a request for labels whatever
    else it carries."""
    d = list(data)
    if d[:4] != list(SYSEX_HEADER) + [CMD_HELLO]:
        return None
    d = d[4:] + [0, 0, 0]
    return d[0], d[1], d[2]


class BoxLink:
    """The host -> box half: labels and value echo, sent as differences.

    It remembers what it last told the box (and what the box last told us),
    and each step() sends only what changed, so a learned mapping, a pattern
    load or a fader drag in the browser all reach the box the same way, and
    a value that came *from* the box is never sent back. A HELLO or a fresh
    port forgets everything, which resends it all in the order the box asks
    for: CLEAR_ALL, every LABEL, then every value.

    step() runs on the MIDI service thread only, never the render loop or the
    MIDI input callback, so a slow or wedged output port can stall nothing
    but the echo. A failed send closes the port and retries every few
    seconds; the box going away is normal, not an error.
    """

    RETRY_S = 2.0

    def __init__(self, in_name):
        self.in_name = in_name
        self.out = None
        self.out_name = None
        self.hello = None            # (proto, fw_major, fw_minor) last heard
        self.sent = 0                # messages written
        self.resends = 0             # full label sets sent
        self.errors = 0
        self.last_error = None
        self._labels = {}            # slot -> label the box has
        self._values = {}            # slot -> value the box has
        self._resend = True
        self._lock = threading.Lock()
        self._retry_t = 0.0
        self._min_gap = 1.0 / ECHO_HZ
        self._last_echo = {}         # slot -> monotonic time of last echo

    # -- called from the MIDI input callback --
    def request_resend(self):
        self._resend = True

    def note_value(self, slot, value):
        """The box has this value now (it just sent it): don't echo it."""
        with self._lock:
            self._values[slot] = value

    # -- called from the service thread --
    def _open(self):
        import mido
        names = [n for n in mido.get_output_names() if is_box(n)]
        if not names:
            return False
        # several boxes, or several ports on one: prefer the one that
        # matches the input we listen on (ALSA suffixes stripped)
        base = port_base(self.in_name)
        names.sort(key=lambda n: port_base(n) != base)
        self.out = mido.open_output(names[0])
        self.out_name = names[0]
        self._resend = True
        print(f"[midibox] output open: {names[0]}")
        return True

    def _send(self, msg):
        self.out.send(msg)
        self.sent += 1

    def step(self, labels, values):
        """labels: {slot: name} for every mapped slot; values: {slot: 0-127}
        for every knob bound to a parameter."""
        import mido
        if self.out is None:
            now = time.monotonic()
            if now < self._retry_t:
                return
            self._retry_t = now + self.RETRY_S
            try:
                if not self._open():
                    return
            except Exception as e:
                self._fail(f"could not open output: {e}")
                return
        try:
            if self._resend:
                self._resend = False
                self._send(mido.Message("sysex", data=clear_all_data()))
                self._labels.clear()
                with self._lock:
                    self._values.clear()
                self.resends += 1
            for slot in ALL_SLOTS:
                want = labels.get(slot, "")
                if self._labels.get(slot, "") != want:
                    self._send(mido.Message("sysex",
                                            data=label_data(slot, want)))
                    self._labels[slot] = want
            now = time.monotonic()
            for slot, v in values.items():
                with self._lock:
                    if self._values.get(slot) == v:
                        continue
                    if now - self._last_echo.get(slot, 0.0) < self._min_gap:
                        continue
                    self._values[slot] = v
                self._last_echo[slot] = now
                ch, cc = slot_wire(slot)
                self._send(mido.Message("control_change", channel=ch,
                                        control=cc, value=v))
        except Exception as e:
            self._fail(f"send failed: {e}")

    def _fail(self, why):
        self.errors += 1
        self.last_error = why
        print(f"[midibox] {why} — retrying")
        self.close_out()
        self._retry_t = time.monotonic() + self.RETRY_S

    def close_out(self):
        out, self.out, self.out_name = self.out, None, None
        if out is not None:
            try:
                out.close()
            except Exception:
                pass

    def state(self):
        return {"out": self.out_name,
                "hello": list(self.hello) if self.hello else None,
                "sent": self.sent, "resends": self.resends,
                "errors": self.errors, "error": self.last_error}


def port_base(name):
    """Port name without ALSA's client:port suffix, which changes on
    every replug."""
    return re.sub(r"\s+\d+:\d+$", "", name or "").lower()
