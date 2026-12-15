# The knob box

A USB MIDI controller with 16 endless knobs (each with a push), 4 banks,
8 switches and a screen that shows a **label and value for every knob**. Its
USB name is `magic-midi-box`. The labels come from this app over SysEx; the
box keeps them in RAM only, so it asks for them again whenever it restarts.

The code is `midibox.py` (protocol, default layout, the `BoxLink` that sends
labels and values) and `MidiInput` in `laserx3.py` (routing, switches,
hot-plug). `scripts/midibox_sim.py` is a fake box on virtual MIDI ports.

## Using it

Plug it in and pick it in **Settings → MIDI input**. If no port is saved,
it is chosen on its own, at launch or when it is plugged in later. Within a
second its tiles show the parameter names and their current values.

- **Turn** a knob: absolute 0–127 over the parameter's whole range. The box
  applies its own acceleration. Encoder modes (relative, catch) from the
  mapping table don't apply to the box: it is kept in step by value echo
  instead, so there is nothing to catch.
- **Push** a knob: its parameter goes back to the factory default
  (spin stopped, position centred, and so on).
- **Switches**: actions or on/off parameters. Under Settings → MIDI input,
  *box switches* says what kind they are:
  - *momentary* (default): a press fires the action or flips blank, pause,
    mono or crossfade; the release does nothing.
  - *latching*: blank, pause, mono and crossfade follow the switch's
    position; one-shot actions (stop spin, DISARM, decay seed and heal) fire
    on every change.
- **LEARN** in Settings → MIDI mapping, then turn a box knob (or flip a
  switch): that bank and knob now drive the parameter, and its tile shows
  the name. A parameter lives on at most one knob and one switch, so it
  leaves its old knob; that knob is then empty. Pushes don't bind.
- **×** on a row returns that parameter to its default knob (if no other
  parameter has been learned there since). **DEFAULT LAYOUT** forgets every
  learned box binding.
- **RESEND LABELS** sends everything again. The box's own menu item *Ask
  host for labels* does the same from the box.

With the box selected, the mapping table's CC column shows box slots:
`B2 K5` is bank 2 knob 5, `SW3` is switch 3. Learned changes are stored in
`settings.json` as `box_map`, as differences from the default layout only
(`""` marks a slot deliberately left empty), so improvements to the default
layout reach everyone who hasn't changed that slot.

## Default layout

| Bank (channel) | Knobs 1–16 |
|---|---|
| 1, the figure | shape, ratio A, ratio B, morph, size x, size y, spin, rotate, x pos, y pos, wave type, 3d solid, dotify, fractal, frac zoom, frac dive |
| 2, colour & effects | hue, hue cycle, brightness, mono, audio amt, audio stop, ilda rate, scope mode, ripple, ripples, ripple spd, tilt X, tilt Y, tumble, perspective, comet |
| 3, copies & movement | copies, spread, falloff, orbit, mirror X, mirror Y, sweep X, X speed, sweep Y, Y speed, flip X, flip Y, comet spd, ilda mode, vec thresh, vec detail |
| 4, modulation | lfo rate, lfo depth, lfo dropoff, lfo target, lfo wave, lfo unipol, bass dest, mid dest, high dest, decay mode, decay amt, decay spread, decay speed, decay life, decay hits, *(free)* |

Switches 1–8: blank, pause, stop spin, **DISARM**, decay seed, decay heal,
mono, crossfade.

`brightness` here is the creative fader, under the brightness ceiling like
every other control.

## Safety

The box is a general MIDI controller and is treated as one. What any MIDI
input may change is limited to an allowlist (`MIDI_ALLOWED` in
`laserx3.py`: the mappable parameters plus the actions). **Arm and the
brightness ceiling are not in it**, and neither LEARN nor a hand-edited
`settings.json` can put them there. DISARM is one-way, as it is for every
controller. See [SAFETY.md](SAFETY.md).

Nothing here touches the laser output path. The box's messages change the
same `engine.p` the browser does, and are subject to the same arm gate and
ceiling downstream.

## Hot-plug and failure

A service thread (`midi-service`) rescans the MIDI ports every 2 s. If the
open port disappears it is closed; when the chosen port returns it is
reopened, and the box gets everything again. This applies to every
controller, not just the box. Choosing *— disconnected —* in Settings stays
disconnected until you choose a port.

Only that thread writes to the box. A send that fails closes the output and
retries every 2 s; the render loop and the MIDI input callback never wait on
it. The Settings status line shows whether the output is open, the last
HELLO, how many label sets have been sent, and any send errors.

## Protocol (as the app uses it)

USB MIDI class device. Match the port name on the substring
`magic-midi-box` (ALSA appends `client:port` numbers that change on replug).
Channels below are 1–16 as people count them; on the wire they are 0–15.

**Box → app**: absolute control changes.

| Control | Channel | CC |
|---|---|---|
| Knob k (1–16) turned, bank b (1–4) | b | 19 + k (20–35) |
| Knob k pushed, bank b | b | 35 + k (36–51): 127 press, 0 release |
| Switch i (1–8), any bank | 16 | 51 + i (52–59): 127 on, 0 off |

**SysEx**: `F0 7D 4D 4D <cmd> <payload> F7`. `7D` is MIDI's non-commercial
manufacturer ID and `4D 4D` ("MM") marks this device. Payload bytes are
7-bit.

| Cmd | Direction | Payload | Meaning |
|---|---|---|---|
| `01` LABEL | app → box | ch (0–15), cc, 0–12 ASCII bytes 0x20–0x7E | Name a control; empty clears it |
| `02` CLEAR_ALL | app → box | none | Clear every label |
| `10` HELLO | box → app | proto, fw major, fw minor | "Send me everything" |

**Value echo**: the same CC on the same channel, 0–127, whenever a mapped
parameter changes in the app (at most 25 a second per knob). The box
ignores an echo for 150 ms after its knob was turned, and never sends a
received value back out.

**On opening the port and on every HELLO** the app sends CLEAR_ALL, then a
LABEL per mapped knob and switch, then a value per knob. After that only
differences go out: a learned or cleared binding sends its LABEL, a changed
parameter sends its value. A value the box itself just sent is recorded as
already known, so it is not echoed back.

Labels for switches are sent though the box doesn't show them yet. A HELLO
whose protocol version differs is logged, not refused.

## Testing without a box

```bash
python scripts/midibox_sim.py        # in one terminal
python laserx3.py --no-audio         # in another: picks the fake box up
```

Then at the simulator's prompt: `show 1` prints bank 1's tiles, `turn 1 5
100` turns bank 1 knob 5, `push 1 7`, `sw 1 1` / `sw 1 0`, `hello`,
`stats` (counts, including anything malformed), and `quit` to unplug it.
Start it again to replug. It behaves like the box: it ignores echoes for
150 ms after a turn and reports any SysEx it can't parse. Virtual ports
need Linux (ALSA) or macOS; Windows has none.
