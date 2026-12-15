#!/usr/bin/env python3
"""
midibox_sim.py — a fake knob box on virtual MIDI ports, so labels, value
echo, banks, pushes, switches and hot-plug can all be tested with no box.

    python scripts/midibox_sim.py              # appear, send HELLO, wait
    python scripts/midibox_sim.py --no-hello   # appear but never say HELLO

Then start the app; it picks the box up on its own (or choose it in
Settings → MIDI input). Type commands at the prompt:

    show [bank]       the box's screen: label and value of every knob
    turn B K V        knob K (1-16) on bank B (1-4) to value V (0-127)
    push B K          press and release knob K's push
    sw I 0|1          switch I (1-8) off / on
    hello             send HELLO again (as the box's menu does)
    stats             what has arrived, including anything malformed
    quit              disappear (the app should notice within ~2 s)

Like the box, it ignores an echo for a knob for 150 ms after that knob was
turned here, and never sends a received value back out. It reports anything
it could not parse, because a silent simulator teaches nothing.

Virtual ports need ALSA (Linux) or CoreMIDI (macOS); Windows has none.
"""

import argparse
import sys
import threading
import time

sys.path.insert(0, __file__.rsplit("/", 2)[0])

import mido  # noqa: E402

import midibox as mb  # noqa: E402

ECHO_GUARD_S = 0.150


class BoxSim:
    def __init__(self, name=mb.BOX_NAME, hello=True, verbose=True):
        self.verbose = verbose
        self.labels = {}      # (ch, cc) -> text
        self.values = {}      # (ch, cc) -> 0-127
        self.turned = {}      # (ch, cc) -> monotonic time of local turn
        self.stats = {"clear_all": 0, "label": 0, "echo": 0,
                      "echo_ignored": 0, "bad": 0, "other": 0}
        self.lock = threading.Lock()
        self.out = mido.open_output(name, virtual=True, client_name=name)
        self.inp = mido.open_input(name, virtual=True, client_name=name,
                                   callback=self._on_msg)
        if hello:
            threading.Timer(0.5, self.hello).start()

    def log(self, *a):
        if self.verbose:
            print("[box]", *a, flush=True)

    def hello(self):
        self.out.send(mido.Message(
            "sysex", data=list(mb.SYSEX_HEADER) + [mb.CMD_HELLO, 2, 0, 1]))
        self.log("HELLO sent")

    def _on_msg(self, msg):
        with self.lock:
            if msg.type == "sysex":
                d = list(msg.data)
                if d[:3] != list(mb.SYSEX_HEADER) or len(d) < 4:
                    self.stats["bad"] += 1
                    self.log("unrecognised sysex", d)
                    return
                cmd = d[3]
                if cmd == mb.CMD_CLEAR_ALL and len(d) == 4:
                    self.labels.clear()
                    self.stats["clear_all"] += 1
                elif cmd == mb.CMD_LABEL and len(d) >= 6:
                    ch, cc, text = d[4], d[5], bytes(d[6:])
                    if ch > 15 or len(text) > mb.LABEL_MAX or \
                            any(b < 0x20 or b > 0x7E for b in text):
                        self.stats["bad"] += 1
                        self.log("malformed LABEL", d)
                        return
                    if text:
                        self.labels[(ch, cc)] = text.decode()
                    else:
                        self.labels.pop((ch, cc), None)
                    self.stats["label"] += 1
                else:
                    self.stats["bad"] += 1
                    self.log("unknown sysex", d)
            elif msg.type == "control_change":
                key = (msg.channel, msg.control)
                if time.monotonic() - self.turned.get(key, 0) < ECHO_GUARD_S:
                    self.stats["echo_ignored"] += 1
                    return
                self.values[key] = msg.value
                self.stats["echo"] += 1
            else:
                self.stats["other"] += 1
                self.log("unexpected", msg)

    def turn(self, bank, knob, value):
        key = (mb.KNOB_CH0 + bank - 1, mb.KNOB_CC0 + knob - 1)
        with self.lock:
            self.values[key] = value
            self.turned[key] = time.monotonic()
        self.out.send(mido.Message("control_change", channel=key[0],
                                   control=key[1], value=value))

    def push(self, bank, knob):
        ch, cc = mb.KNOB_CH0 + bank - 1, mb.PUSH_CC0 + knob - 1
        for v in (127, 0):
            self.out.send(mido.Message("control_change", channel=ch,
                                       control=cc, value=v))

    def switch(self, i, on):
        self.out.send(mido.Message("control_change", channel=mb.SWITCH_CH,
                                   control=mb.SWITCH_CC0 + i - 1,
                                   value=127 if on else 0))

    def tile(self, bank, knob):
        key = (mb.KNOB_CH0 + bank - 1, mb.KNOB_CC0 + knob - 1)
        with self.lock:
            return self.labels.get(key), self.values.get(key)

    def screen(self, bank):
        rows = []
        for k in range(1, mb.KNOBS + 1):
            label, value = self.tile(bank, k)
            rows.append(f"  {k:2d} {label or f'CC {mb.KNOB_CC0 + k - 1}':12s}"
                        f" {'' if value is None else value:>3}")
        return f"bank {bank}\n" + "\n".join(rows)

    def close(self):
        self.inp.close()
        self.out.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--no-hello", action="store_true")
    args = ap.parse_args()
    box = BoxSim(hello=not args.no_hello)
    print("fake knob box up — type 'help' for commands", flush=True)
    try:
        for line in sys.stdin:
            w = line.split()
            if not w:
                continue
            try:
                if w[0] == "show":
                    banks = [int(w[1])] if len(w) > 1 else range(1, 5)
                    for b in banks:
                        print(box.screen(b))
                elif w[0] == "turn":
                    box.turn(int(w[1]), int(w[2]), int(w[3]))
                elif w[0] == "push":
                    box.push(int(w[1]), int(w[2]))
                elif w[0] == "sw":
                    box.switch(int(w[1]), w[2] != "0")
                elif w[0] == "hello":
                    box.hello()
                elif w[0] == "stats":
                    print(box.stats)
                elif w[0] in ("quit", "exit"):
                    break
                else:
                    print(__doc__.split("Type commands at the prompt:")[1]
                          .split("Like the box")[0])
            except (IndexError, ValueError) as e:
                print(f"? {e}")
    except KeyboardInterrupt:
        pass
    box.close()


if __name__ == "__main__":
    main()
