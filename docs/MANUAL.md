# Manual

Everything the synth can do, panel by panel. For installation see
[INSTALL.md](INSTALL.md).

## Control

You drive the synth from three places at once — a browser control
surface, a MIDI controller, and the preview-window keyboard — and they
all stay in sync. The rest of this section is grouped by what you're
doing: the interfaces first, then shapes, modulation, colour, position
and geometry, the mask, the external sources (ILDA / vectoriser / text),
the pattern bank, and finally settings.

### Interfaces

**Browser UI** (`--web`, default port 8080, `--web-port` to change): a
single self-contained page — vanilla JS, no build step, no internet
needed. Laid out as visualiser + pattern bank on the left and three
columns of controls on the right, everything on screen at once at 1080p.
It collapses to fewer columns on narrow windows and stacks fully on
mobile. Live beam view with phosphor glow, shape buttons, a fader for
every parameter, bass/mid/high meters, and the ARM / brightness-ceiling /
BLANK controls in the top bar. The server binds to all interfaces, so a
phone or tablet on the same LAN works as a wireless control surface —
`http://<machine-ip>:8080`.
State echoes to the page at 5 Hz and frames stream as compact binary over
a WebSocket at 30 Hz. No auth — it's for your LAN, not the internet.

The startup message prints `http://laserx3:8080/`. That friendly name
resolves if you set the machine's hostname to `laserx3` (`hostnamectl
set-hostname laserx3`) or add it to `/etc/hosts`; otherwise just use
`http://localhost:8080/` on the same machine, or the machine's IP from
elsewhere on the LAN.

**Output monitor** (MONITOR button, top right): opens the beam view in its
own window — black background, no panels, scaled to fill and letterboxed
to the square scan field. Drag it to a second screen or projector and
double-click for fullscreen; the cursor hides itself when idle. It reads
the same frame stream as the control surface, so it shows exactly what the
laser is doing, mask included — handy as a stand-in display when there's
no laser to hand, or as an audience-facing view while you work the
controls on the main screen. It reconnects on its own if the synth
restarts, and clicking MONITOR again focuses the existing window rather
than opening another. The address is `/monitor`, so you can also just open
`http://localhost:8080/monitor` directly (or from another machine on the
LAN). The mask outline is deliberately not drawn here — it's an editing
aid, and this is meant to be a clean feed.

**MIDI**: every parameter, and the pause / stop-spin / blank / disarm
actions, can be mapped to a MIDI CC or note — there's no fixed mapping
to memorise. Open **Settings → MIDI mapping**, hit LEARN on any row, and
move a knob or press a pad to bind it; bindings persist in
`settings.json`. Rotary encoders get a per-row mode (absolute / relative
/ soft-takeover) — see [Settings](#settings). Pattern recall is mapped
the same way from the pattern bank (the ♪ button). On launch the synth
auto-connects to the first real controller (never the ALSA "Midi
Through" loopback); pick a specific port in Settings → MIDI input, or
pass `--midi <substring>` for a one-off session. The activity dot in the
header and Settings lights on any incoming message and the modal shows a
running count, so "working but unmapped" and "no data at all" look
different. A controller that is unplugged reconnects by itself when it is
plugged back in.

**Knob box**: the 16-knob, 4-bank box with a screen (`magic-midi-box`)
has its own layout of 64 knobs and 8 switches, shows every parameter's
name and value on its screen, follows changes made anywhere else, and
resets a parameter when its knob is pushed. LEARN works with it the same
way. See [MIDIBOX.md](MIDIBOX.md).

**Keyboard** (desktop window): `1–9` shapes, `←/→` ratio A, `↑/↓` ratio
B, `[`/`]` size, `m` morph, `s` spin, `h` hue, `a` audio amount, `d`/`D`
copies up/down, `c` mono, `f`/`g` flip X/Y, `SPACE` blank, `v` beam view,
`.` disarm the laser (`shift-.` arms it), `ESC`/`q` quit (blanks the laser
on the way out). The window lists them, so this is a reference rather than
something to memorise.

### The desktop window

The window the app opens is a **launcher**, not a control surface — you run
the synth from the browser. It shows:

- the **URL to open in a browser**, for localhost and for this machine's
  hostname (the second is what other devices on the network use)
- **open browser** and **quit** buttons
- three lines of status: the output device and whether the laser is armed,
  the frame rate and point budget, and how many browser windows are
  connected

Arming, blanking and every parameter stay in the browser. The arm state is
shown here as read-only text and turns red when the laser is live, but it
is not a control: two places to arm a laser is two places for them to
disagree about whether it is armed.

The window is drawn at twice its base size, backing off if the display is
too small; `--gui-scale N` overrides that and is used exactly as given.
Press **`v`** for a full-window beam view — what this window used to be —
and `v` again to come back. Closing it, or **QUIT**, blanks the laser and
stops the app.

The keyboard shortcuts listed above still work while this window has focus,
including `.` to disarm without reaching for the browser.

If the control surface could not start — almost always because another copy
is already running and holding the port — the window says so in place of the
URL, rather than showing an address with nothing behind it. The synth itself
still runs.

### error.txt

Every run writes `error.txt` beside the executable (or next to the scripts
from a checkout), and keeps the run before it as `error.prev.txt`. It holds
a line per startup step, each arm and disarm with the ceiling and device in
force at the time, and a full traceback if anything crashes.

The breadcrumbs matter more than the traceback. The Helios is driven through
ctypes, MIDI through rtmidi and the window through SDL — a fault inside any
of those can take the process down with no Python traceback at all, and then
the last line in the file is the only evidence of how far it got. It
survives `kill -9` for the same reason: every line is written and closed on
its own rather than buffered.

If you are reporting a problem, send this file.


### Shapes

Fifteen generated shapes plus four external sources (ILDA, vectoriser,
text, and a hand-drawn custom polygon — covered under *Sources* below).

Shapes with settings of their own (wave, scope, 3d, fractal, creature,
growth, and the four sources)
show them in the **Parameters** panel, at the top of the last column, titled
with the shape's name. It shows only the current shape's settings, and
disappears for shapes that have none: those use just ratio A, ratio B and
morph in Geometry. To reach a source's controls (choose an ILDA file, start
the webcam), pick its shape button first. Dropping a `.ild` file or an image
anywhere on the page still works from any shape.
The maths shapes — lissajous,
rose, hypotrochoid, wave, harmonograph, polygon, scope, superformula,
maurer, knot, 3d, fluid, fractal, creature and growth — share the
ratio A / ratio B / morph controls, which each shape interprets in its
own way.

**Polygon**: ratio A sets the side count — 1 draws a single line (morph
tilts it from horizontal toward vertical), 2 a line through the centre,
then 3 triangle, 4 square, 6 hexagon, up to 12. Morph rounds the
corners, all the way to a perfect circle at 1.0. Ratio B is a star skip:
2 on a 5-sided polygon draws a pentagram, 7-sided with skip 3 a
heptagram, and so on. Points are spaced by arc length, so edges scan at
even brightness.

**Wave**: draws a classic oscillator waveform across the field — sine,
triangle, saw, square or pulse, chosen in the Parameters panel. Ratio A
sets the number of cycles; morph controls amplitude (or duty cycle, for
pulse).

**Scope** (Parameters panel): an audio visualiser with
five modes, selectable by button — *waveform* (classic oscilloscope
trace), *vu meter* (level bar that grows with loudness), *spectrum*
(bass/mid/high skyline from the FFT), *radial* (waveform wrapped around a
circle), and *xy* (Lissajous plot of the waveform against a delayed copy
of itself). Each falls back to a calm idle shape when no audio is
present.

**Superformula**: one equation that morphs continuously through circles,
polygons, stars, flowers and blobs. Ratio A is the symmetry (how many
lobes), ratio B and morph shape the lobes between fat and spiky. It
rewards being modulated rather than set: put the oscillator or an audio
band on morph and it walks the whole family.

**Maurer**: walks a rose curve in fixed degree steps and joins the
positions with straight chords, which interfere into a dense moiré
lattice. Ratio A sets the petal count. Ratio B picks the lattice and, with
it, the density — it runs from 20 chords at 1 up to 360 at 11 and 12.
That matters on real hardware: at the default 800 points a 20-chord
lattice gets 40 points per chord and draws crisply on anything, while the
360-chord version gets barely two, which is less time than the galvos need
to cross the field, so it comes out soft and dim. If you want the dense
ones sharp, raise the point count (Settings, or the per-pattern override)
and accept the lower frame rate.

**3D** (Parameters panel): eight wireframe solids — sphere, box,
torus, pyramid, cone, cylinder, octahedron and tetrahedron — picked by
button. Ratio A is the detail: spiral turns for the sphere, coil turns
for the torus, base sides for the pyramid, slant lines for the cone,
uprights for the cylinder. Morph is the proportion: tube radius, height,
or stretch depending on the solid. Ratio B is unused.

These are genuinely three-dimensional, not drawings of solids: the shape
is built in space and projected, so *tilt*, *tumble* and *perspective* in
the Effects panel turn a real object and the parallax is real. Tumble is
what sells it — a laser beam has no shading, so motion is the only depth
cue there is.

Each solid is built already turned slightly away from the viewer. That is
deliberate and worth leaving alone: seen exactly face-on, a box's four
uprights point straight at you and collapse to four dots, which puts a
lot of the frame's points on very little screen. The tilt faders turn the
solid from that starting attitude, so their centre position is the good
one.

A wireframe cannot generally be drawn as one closed loop without
retracing — a cube's corners each join three edges — so the connecting
edges (a prism's uprights, a cone's slant lines) are drawn twice. That is
the right trade: the alternative is a blanked jump, and closed curves
with no blanked travel is the property the whole output path is built
around.

**Fluid**: a small fluid simulation rather than an equation — point
vortices stirring a closed loop of "dye" around a circular vessel. Ratio A
is the number of vortices (1 to 12), ratio B how hard they stir, and morph
how much slack the loop is allowed: taut holds a droplet that billows and
throws off tendrils, loose lets the flow stretch it into spirals and roll
them up, which is the marbled, swirling-dye end. Four or more vortices
interacting is a chaotic system, so it never repeats.

It is the one shape that responds to *time* rather than to a phase, and
that shows up in two places. PAUSE freezes the flow exactly where it is
rather than holding a figure, and recalling a pattern starts the flow again
from the beginning — the vortices are seeded the same way every time, so a
saved pattern opens the way it did when you saved it, but the sequence
after that is the simulation's, not the pattern's.

It is also the most expensive shape here by a good margin — about 2.6 ms of
a frame where the others take a fraction of that. At 800 points and 30 kpps
there is 27 ms in a frame, so it is comfortable, but if you are running a
high point count on a slow machine this is the shape that will show it
first.

**Fractal** (Parameters panel): four fractals, picked by button — **koch**,
**tree**, **mandelbrot** and **julia** — each drawn as one continuous line,
so the beam never jumps. Ratio A is the depth in all three; ratio B and morph mean
something different for each, and the Parameters panel says what.

- **Koch**: the snowflake. Ratio B is the starting polygon (3 is the classic
  snowflake, 4 a square one, up to 8). Morph is the angle of the bumps and
  runs both ways from the middle: at 0.5 the edges are flat (a plain
  polygon), above it the bumps point out (the classic snowflake is at about
  0.88), below it they bite in.
- **Tree**: a branching tree, each branch splitting in two. Ratio B is how
  much shorter each generation of branches is, and morph is the angle
  between the two halves of every fork, from 10° up to 180° (a T). Put the
  oscillator or an audio band on morph and the tree opens and closes.
- **Mandelbrot**: the outline of the Mandelbrot set, traced as a line of
  constant escape time (an *equipotential*): a closed curve around the set
  that hugs it closer the deeper you go. At ratio A 1 it is a smooth
  outline; at 12 it shows the bulbs, the antennae and the spike. The
  outline is traced the first time the type is picked, and the deeper
  detail fills in over about a second.
- **Julia**: the outline of a Julia set, the Mandelbrot set's relatives:
  each point c gives a different one. Morph moves c along a path, picked
  with ratio B: **1** runs just inside the edge of the Mandelbrot set's
  main body (every shape on the way is one connected loop, from nearly a
  circle to tightly curled), **2** is the classic circle of radius 0.7885,
  which goes outside the set and back, and **3** circles the left bulb
  (the "basilica" family). Put the oscillator on **morph** with a saw wave
  and the shape morphs continuously round the path. Where c is outside the
  set, the true Julia set is dust, not a loop, so the depth eases off on
  its own there and comes back as the shape re-forms. It is recomputed
  every frame that c moves, at about 2–4 ms; when c is still, it costs
  nearly nothing.

**Depth is continuous.** The ratio A fader steps in whole levels, but put
the oscillator or an audio band on **ratio A** and the depth moves
smoothly: Koch spikes rise out of flat edges, tree twigs grow from their
tips, and the Mandelbrot line flows between levels. That is the way to
play it.

**Zoom** (Parameters panel, and an oscillator and audio target) dives
into the figure and adds detail as it goes, so you keep falling into new
structure instead of magnifying a line. Koch dives into its top corner,
the tree into its left-hand spiral, the Mandelbrot into a spot chosen
with ratio B (the whole set, the antenna above the top bulb, the spike,
the edge of the left bulb, or the antenna tip), and the Julia set into its
right-hand tip.

**Dive** (Parameters panel, ↺ returns it to 0.50) zooms continuously, and
for **koch** and **tree** it never ends. Above 0.50 it dives in, faster
the further up; below 0.50 it zooms back out to the whole figure and stops
there. Koch and the tree are exactly self-similar: one step further in
(3× for the classic snowflake) with one more level of detail is the same
picture you started from, so the dive loops back without a visible seam
and can run for as long as you like. The tree turns a little with every
step, so its dive is a slow spiral. The Mandelbrot and Julia sets are not
self-similar in that exact way, so their dive stops at full zoom. Dive
adds to the zoom fader, so zoom still sets where a dive-out comes to rest,
and recalling a pattern starts a dive from the top. Whatever is pushed out of
the field is blanked, and the beam crosses that part quickly in the dark,
so the points go on what you can see.

Detail costs points. At the default 800 points a Koch curve past depth 5
or a tree past 8 levels has more corners than samples, and comes out soft
— the same trade as the dense Maurer lattices. Raise the point count if
you want it crisp, or use zoom: a zoomed view spends the points on the
part on screen.

Selecting `fractal` stops spin, as text and ILDA do: the tree and the
Mandelbrot have a right way up.

**Creature** (Parameters panel): an animal that swims, drawn as one
unbroken outline. Nothing that trails is animated directly: it follows
where the body was a moment ago, which is what makes it look alive.

- **Jellyfish**: ratio A is the number of tentacles, ratio B their length,
  and morph how loosely they trail. From three tentacles up, the middle
  ones are the thicker, ruffled mouth arms.
- **Eel**: ratio A is the number of waves along its body, ratio B its
  length, and morph how tightly it turns. It roams the field and turns back
  before the edge.

The jellyfish has three paths. **STAY** bobs in the middle. **ROAM** swims
about the field and turns back before the edge. **CROSS** swims right across
and out of one side, then comes back in from it at another height; the beam
is dark for a moment while it is out of sight. In both it goes where each
squeeze of the bell pushes it, so swim pace and kick set its speed. The
**size** fader sets the animal, not the journey: turn it down for a small
jellyfish with the whole field to swim in. CROSS is at its best with rotate
at zero; turned, it stays out of sight for a few seconds between passes.

**Swim pace** is how fast it swims on its own. **Kick** (a fader, and an
oscillator and audio target) is the one for music: it squeezes the
jellyfish's bell, and the squeeze is what pushes it along; for the eel it is
a burst of speed. Route bass to *creature kick* in the Audio panel and it
swims to the beat. At pace 0, only the kick makes it swim.

Selecting `creature` stops spin, as for the fractals.

**Growth** (Parameters panel): one closed line that keeps getting longer.
It may not touch itself and it may not leave the field, so it folds: a ring,
then a ruffle, then fingers, then something like brain coral.

- **Ratio A** is how fine the folds are.
- **Ratio B** is the symmetry. At 1 it grows wild. From 2 to 12 it grows
  that many matching arms, like an anemone or a coral flower. Changing it
  relaxes the figure back to a ring and starts again, so the oscillator and
  audio don't reach it here.
- **Morph** runs from thin coral fingers with space around them to fat lobes
  with narrow gaps.
- **Growth rate** works like spin: 0.50 is stopped, above it grows, below it
  withers back toward the ring. At full speed it fills the field in about
  nine seconds; at the default 0.65, in about thirty. It is an oscillator
  and audio target: set it to 0.50 and route bass to *growth rate*, and it
  grows only on the beat.
- **CYCLE** grows, holds, withers and starts again. **HOLD** fills the field
  and stays, still drifting gently.
- **The dish** is what it grows inside: **round**, **square**, **heart**,
  **star**, or **drawn**, which is the outline you drew for the custom shape
  (until there is one, it uses the round dish). The shape shows best with
  fine folds, ratio A 8 and up. Symmetry needs the round dish; ratio B does
  nothing in the others. Changing dish starts the growth again.
- **Swell** fattens every fold and narrows the gaps. It changes only what is
  drawn, not the growth, so it suits a beat: route bass to *growth swell*
  and the whole figure throbs.
- **Drift** is how much it stirs: 0 is still, 0.50 gentle, 1 restless.
- **NEW SEED** starts a different growth. The seed is saved with a pattern,
  so a pattern always grows the same way. It can be put on a MIDI pad.

It is a simulation, like the fluid: PAUSE freezes it, and recalling a
pattern starts it from the ring. It is also one of the dearer shapes, at
about 1 ms a frame, with peaks of around 10 ms at ratio A 12. If a
fold ever does pass through another, which hard modulation of ratio A can
cause, the figure notices, relaxes to a ring and grows again.

### Effects

Three effects in the Effects panel (column 2). All are off at their
defaults, and all apply to *every* shape and source, ILDA and text
included.

**Ripple**: pushes the curve in and out along its own edge. *ripples*
sets how many waves travel around it, *ripple spd* how fast they move.
Small amounts breathe; large amounts turn a circle into a flower.

Faders whose neutral value is the *middle* of the track — spin, orbit,
tumble, both tilts, ripple spd, comet spd, x/y pos and the vectoriser's
brightness and contrast — carry a small ↺ button between the label and
the slider. It puts the fader back to 0.50 exactly, which a drag cannot
reliably do.

**Tilt / tumble / perspective**: rotates the figure in 3D. *tilt x* and
*tilt y* aim it (0.5 is straight on), *tumble* rotates it continuously,
*perspective* controls how strongly the far side shrinks. Flat shapes
read as a card turning; the *knot* and *3d* shapes read as solid
objects.

**Comet**: a bright head that travels along the path, leaving the rest
dim — the beam keeps scanning the whole figure, so what you get is a
chase rather than a shortened stroke. *comet* sets how much of the
figure falls away behind the head, *comet spd* the travel speed
(0.5 is stationary, below it runs backwards).

Each of the Effects, Duplicator, Audio and Oscillator panels has a small
**on/off switch** in the top right of its heading. Switching a panel off
bypasses that whole stage while leaving its faders exactly where you left
them, so you can drop the duplicator or the oscillator out of the picture
and bring it back without rebuilding the setup. A bypassed panel dims its
controls so it is obvious at a glance that they are not reaching the beam.
The switch drives the same parameter the render loop reads, so MIDI and
the preview keyboard stay in step with it. (Audio's switch is the AUDIO
STOP control under a different name — one kill switch, two places to
reach it.)

**RESET ALL**, above the Oscillator panel, puts every parameter back to
its default. It asks twice: the first press arms it, the second does it,
and it disarms itself after a few seconds. Installed sources — text, an
ILDA file, the custom polygon — are left alone; the reset is for settings,
not for content you loaded.

### Modulation

Three ways to move parameters without touching them: the oscillator
(automatic), audio reactivity (sound-driven), and sweep (positional,
under *Position & geometry*).

**Oscillator (LFO)** (top of column 3): a low-frequency oscillator that
sweeps one parameter over time, for hands-free movement. Pick a
**target** (morph, size, hue, ratio A/B, spin, position, dup spread,
dotify, ripple, tilt y, comet, falloff, fractal zoom, decay amount, decay
spread, creature kick, growth rate or growth swell) and a **wave** (sine, triangle, square, saw, or random
sample-and-hold), then set **rate**, **depth** and **dropoff**. The LFO
moves the target *around its current fader value* rather than
overwriting it, so the fader still sets the centre and the oscillator
swings around it — depth 0 switches it off. Dropoff decays the swing
across each cycle, so the movement settles toward the base value instead
of oscillating evenly. It's a normal parameter, so it's mappable and
saved in patterns — you can store a look that breathes on its own.

**UNIPOLAR** (button, Oscillator panel) changes what "around" means. By
default the swing is *bipolar*: it goes equally above and below the fader
value. That is wrong for any target whose zero sits at the middle of its
track. Put a bipolar sweep on **spin** and it crosses the stopped point
twice a cycle, so the figure turns one way, stops, turns back — a
ping-pong rather than a spin. Switch to unipolar and the swing only ever
*adds*: spin rises above its fader value and settles back without ever
reversing, so you get one continuous direction whose speed moves. The
same applies to tumble, orbit, the tilts and the two speeds that run
backwards below halfway. It works with all five waves — unipolar sine is
a smooth swell, unipolar square gates between two speeds, unipolar saw
ramps and restarts. Depth means the same total travel in both polarities,
so switching does not change how far the parameter moves, only where it
moves from.

**Audio reactivity**: capture comes from the system's default input
until you choose another under **Settings → Audio input** (see
[Settings](#settings)). Levels are adaptively
normalised, so it works without gain fiddling. Each frequency band —
bass, mid, high — has a **destination dropdown** in the Audio panel
selecting which parameter it drives. Defaults are bass→size, mid→morph,
high→brightness, but you can point any band at size, morph, brightness,
hue, spin, dup spread, dotify, X/Y position, ratio A, ripple, comet,
perspective, falloff, fractal zoom, decay amount, decay spread, creature
kick, growth rate or growth swell, or *off*. Note the modulation only pushes a value
*up* from where its fader sits, so a destination whose fader is already at
maximum has nowhere to go — falloff in particular defaults to 1.0, so pull
it down before routing a band at it.
Multiple bands can target the same parameter (they add). Modulation is
additive around the current fader value, so your faders still set the
baseline, and routings are saved in patterns. **AUDIO STOP** (Audio
panel) is a master kill switch: one click freezes all band modulation
*and* drops the scope shapes to idle. The **audio amount** fader scales
the overall depth.

### Colour & beam

**Hue** (Colour panel): a strip of colour swatches sets the base hue —
click one to jump straight to that colour. Hue is still a normal 0–1
parameter under the hood, so it remains MIDI-mappable (a CC sweeps
continuously through the wheel) and is captured in patterns; the
swatches are just a faster way to pick by eye than a fader.

**Rainbow / mono**: by default a rainbow gradient spans the whole figure
(and all duplicator copies, each a different slice). The MONO toggle
(Colour panel) switches to a single colour set by the hue swatches; the
hue cycle fader still animates it, so a slow cycle gives a gently
colour-shifting single beam. Good for single-colour lasers and cleaner
looks.

**Dotify** (Colour panel): breaks the beam into dots instead of a
continuous line — 0 is solid, full is 1-in-8 points lit. Sharp dots at
the cost of brightness (fewer lit points = dimmer; nudge brightness up to
compensate). Dots sit at fixed positions along the curve, so they rotate
and morph with the shape, and combine with the duplicator.

**Duplicator**: copies (1–6) repeat the figure around a ring. MIRROR X /
MIRROR Y reflect every second copy for kaleidoscope-style symmetry — 2
copies + mirror X gives the figure and its mirror facing each other.
Spread sets the ring radius, falloff shrinks each successive copy
(echo-style; full right = all equal), orbit rotates the whole ring
(bipolar — centre is stopped). Copies are joined by blanked travel moves,
so there are no bridge lines. The point budget is shared across copies,
so more copies = fewer points each; with 6 copies of a detailed shape,
raise `--points`.

### Position & geometry

**Rotate** (Geometry panel): a static rotation offset (0–360°) added on
top of the continuous spin, for setting a figure at a fixed angle.
Switching to a source shape (text, ILDA or vector) defaults *spin* to
stopped, since those are usually meant to sit still — use rotate to
angle them.

**Size X / Y** (Geometry panel): independent X and Y scale with a 🔗 LINK
SIZE toggle. Linked (the default), the two faders move together and stay
equal; unlink to stretch a shape into an ellipse, a wide line, or any
aspect ratio. Both axes and the link state are saved in patterns; the
audio/LFO "size" destination drives the X axis (and Y too when linked).

**Position & sweep** (Position panel): X/Y position faders offset the
whole figure (0.5 = centred; parts pushed past the edge clamp at the scan
limits). Sweep auto-wanders the centre — and X and Y are **independent**,
each with its own depth and speed fader, so you can set a slow
Lissajous-style drift with different rates per axis, or sweep only one
axis. Manual position and sweep add together.

**Flip X / Flip Y** (Position panel): mirror the entire output, position
and sweep included — for projector orientation, rear projection, or
bounce mirrors. These are artistic flips that affect preview and laser
together (distinct from the hardware orientation flip below).

**Monochrome projector** (Settings): for a projector with only one laser
diode. Tick **mono laser** and pick red, green or blue — picking a colour
ticks the box for you. Every point is then redrawn at the strength of its
brightest channel, on the colour you chose, so the figure is drawn *whole
and continuously* rather than dropping out through the parts of a hue sweep
your device cannot produce. Simply muting the missing channels would leave
a red-only projector drawing about two thirds of a rainbow-coloured figure;
this draws all of it, at even brightness.

This is not the same as the **MONO** button in the Colour panel. MONO picks
one hue out of the palette and is a creative choice you might change
between patterns; this describes your hardware and stays put. They compose
— MONO green on a blue-only projector comes out blue. The hue swatches and
hue cycle keep working, they just stop making a visible difference.

**on/off only (TTL)** covers the usual case: these projectors switch the
diode rather than dim it, full power or dark with nothing between. Leave it
ticked and the level is cut to a clean on/off rather than a graded value the
hardware cannot render, with **on threshold** setting where the cut falls.
The threshold is relative to the brightest point in each frame, so turning
the brightness fader down does not silently blank the whole figure, and a
comet still reads as a comet — it just becomes a hard-edged arc instead of a
fade. Untick it only for a mono projector with real analog modulation.

> **The brightness ceiling does not work on a switched projector.** It caps
> output by scaling amplitude, and a diode that is switched has none — at a
> 5% ceiling it still fires at full power while the header reads 5%. The
> bring-up procedure in `docs/SAFETY.md` §2 assumes an analog device; on this
> hardware use the key switch, shutter, eyewear and distance instead, and
> treat every armed frame as full power.

Unlike the projection geometry correction, this *does* change the preview
and the monitor window as well as the beam: on a one-colour projector a
rainbow on screen would misrepresent what lands on the wall.

**Projection geometry** (Settings → Projection geometry): corrects
keystone and lens distortion on the **laser output only** — the preview
is deliberately left uncorrected so it stays a true reference. Click SHOW
TEST PATTERN to project an alignment grid (white border + grid, cyan
centre cross, red corner ticks), then drag the four corners of the editor
to match your surface — a full perspective (homography) warp, so it
handles keystone, tilt and trapezoid, not just scaling. The pincushion /
barrel slider adds a radial term for lens-style bulge (positive =
pincushion, negative = barrel). RESET GEOMETRY clears it. All of it
persists in `settings.json` and applies after the orientation flips, in
projector space.

**Projector orientation**: the DAC output mirrors X by default so the
projected image matches the preview (this also makes spin direction agree
between wall and screen). If your projector is mounted the other way,
launch with `--no-hw-flip-x`; `--hw-flip-y` is there too. This is a
hardware correction on the DAC stream only.

### Mask

**Mask** (panel under Text, collapsed by default — click the header to
open): draw polygons over the live beam and the
output is blanked outside them — on the laser and the monitor **both**,
unlike projection geometry, which is laser-only. Use it to keep light off
a window or a doorway, to fit the show to an irregular surface, or to cut
the audience side out of a wall wash.

Hit **DRAW…**, then click on the scope to lay down points; the shape
closes back to the first point and updates the laser live as you go.
**SELECT** drags a point, **DELETE** removes one, **UNDO** drops the last.
**NEW SHAPE** starts another polygon — a mask can hold up to 8 shapes (64
points each), and anything inside *any* of them counts as inside.
**INVERT** flips the whole thing, turning keep-inside into block-inside so
you can knock two windows out of an otherwise full field. **DONE** leaves
edit mode; the outline stays on the scope as a dim dashed guide whenever
the mask is on.

Name a mask and hit SAVE to keep it — saved masks appear as chips below
and reload with a click, so a venue's mask survives between sessions
(`masks.json`). Masks are independent of the pattern bank: the mask is
about the room, not the visual, so it stays put as you switch patterns.
The live mask (shapes, invert, on/off) persists in `settings.json` and
comes back on restart.

Two things worth knowing. The mask is applied to the shared frame before
the projection-geometry warp, so it's defined in the same space the
monitor shows — align the geometry first, then draw the mask, and the
boundary lands on the wall where the preview said it would. Turning on
the alignment test pattern (Settings → Projection geometry → SHOW TEST
PATTERN) while drawing is the practical way to line a mask up to a real
surface.

> **This is a blanking mask, not a safety interlock.** The galvos still
> traverse masked areas with the beam off; a scanner fault or a lost frame
> is not covered by it. It is a projection-mapping tool. Keep using proper
> mounting, aiming and power discipline for anything safety-critical.

### Performance

**Performance** (panel under Mask, open by default; turn it off in
Settings → Engine → *performance panel*) shows whether the render loop is
keeping up with the laser. It updates once a second.

- **FPS**: frames actually sent per second, against the target
  (pps ÷ points). It turns amber when it falls more than 5% short.
- **PPS**: points actually sent per second, against the scan rate set in
  Settings. A shortfall here means the laser is drawing fewer points than
  you asked for.
- **POINTS**: points per frame, and how many of them are lit. It says
  *pattern override* when the loaded pattern sets its own.
- **Loop load**: the loop's own work against the frame budget
  (points ÷ pps). Under 100%, every frame is ready before the laser
  needs it. Over 100%, frames go out late and the frame rate falls. The
  bar turns amber at 60% and red at 90%.

The table below the bar breaks the time down:

- **render**: the shape and its effects alone, average and peak.
- **loop work**: everything before the frame reaches the output: render,
  mask, preview, the browser feed and geometry.
- **worst frame since reset**: the slowest frame since you last pressed
  **RESET COUNTS**, so a single stutter between two glances still shows.
- **device wait**: time spent inside the output. On the Helios this is
  the DAC pacing the loop, so a large number here is spare time, not
  load.
- **late frames**: frames whose work went over budget, in the last second
  and since reset. Each one is a moment the laser had nothing new to draw.
- **output drops**: frames the output refused.
- **process CPU**: the whole app's CPU use, as a share of one core.
- On the LaserCube: frames sent and dropped, and its buffer.

On Linux it also warns when the CPU clock is capped below its maximum,
because every timing then reads high.

To test a heavy pattern before a show, press RESET COUNTS, run the
pattern with its modulation for a minute, then read *worst frame* and
*late frames*. If both stay under budget and at zero, the pattern holds
its scan rate.

### Sources: ILDA, vectoriser, text, custom shape

These three feed the render pipeline instead of a generated shape — and
every effect above (spin, size, position, colour, dotify, duplicator,
sweep, flips) still composes on top.

**ILDA import** (Parameters panel, `ilda` shape): plays standard `.ild` laser files
— all point formats (2D/3D, indexed and true colour, embedded palettes;
files without a palette get an approximation of the ILDA 64-colour
palette). Pick a file from the dropdown (this switches the shape to
`ilda`), drop a `.ild` onto the page, or use UPLOAD — files land in the
`ilda/` folder, so you can also just copy them there. The **playback**
slider runs animations from freeze (0) to 24 fps; LOOP / PING-PONG /
SINGLE set the traversal. File colours are used as authored (MONO
overrides them). Saved patterns remember which ILDA file they used and
restore it on load, including MIDI-triggered loads. Safety note: unlike
the synth shapes, ILDA files can contain beam dwells — the importer scans
for long runs of lit points at one coordinate and prints a warning; treat
warned files with care at full power.

**Vectoriser** (Parameters panel, `vector` shape): traces the edges of images
or live webcam video and scans them as laser paths, coloured by sampling
the source — point a camera at someone and the beam draws their outline
in their own colours. Two sources: drop/upload an image, or pick a camera
from the dropdown. Pipeline: brightness/contrast → blur → Canny edge
detection → contour simplification → paths ordered to minimise beam
travel. The four filter faders shape it live: **brightness**/**contrast**
precondition the image, **threshold** sets edge sensitivity, **detail**
trades fidelity for scanability (start low for camera mode). Filter
settings are saved in patterns; the image/camera source itself isn't.
Requires `opencv-python-headless`; without it the panel just reports the
missing dependency. If the projected image flickers, lower detail, raise
threshold, or raise `--pps`.

**Text** (Parameters panel, `text` shape): type a string and it's projected
as laser text in one of three single-stroke vector fonts — plain, script
(italic), or bold (outline). The fonts are Hershey-style single strokes
(no fills), so they scan efficiently. Macron vowels for te reo Māori are
supported (ā ē ī ō ū); the **ā** button adds a macron to the last vowel
typed. Selecting text switches the shape to `text`.

Hit the **text** shape button and the text box appears in the Parameters
panel with the cursor already in it.

**Custom shape** (Parameters panel, `custom` shape): click EDIT POINTS… to
open a point editor and draw your own polygon — straight edges connect
the points in the order you click them, closing back to the first one.
ADD mode places a new point on each click; SELECT lets you click-and-drag
an existing point to reposition it; DELETE removes a clicked point.
UNDO LAST and CLEAR ALL round out editing. USE SHAPE applies the points
and switches to the `custom` shape (CLOSE discards the edit instead).
Points are capped at 64 and saved/restored with the pattern.

**LIVE EDIT** (amber when on) sends every change to the output as you
make it, including while you drag a point, and draws the real beam under
your points in the editor. Because that is the actual output, size, spin,
position and the effects all show, so the beam only sits exactly on your
points at full size with everything else neutral. It goes wherever the
output goes: **if the laser is armed, it is drawing your edits live**.
CLOSE (or Escape) still means discard: it puts back the shape and points
that were playing when you opened the editor. USE SHAPE keeps them, and
switching LIVE EDIT off mid-edit also puts the old ones back. The toggle
stays as you left it between openings, so reopening the editor with LIVE
EDIT on switches the output to your shape straight away.

Points dragged on top of each other (or very close) draw a small circle
there instead of a line. A polygon with no length would put the whole
frame on one spot, which is a parked beam.

**Decay** (Parameters panel, under the custom shape): makes the outline
drip, dissolve, shatter or fray, starting from places you choose. Each
starting place is a **seed**. To place one, open EDIT POINTS…, pick
**SEED** and click on the outline; click a seed again to remove it. Seeds
take effect on the output immediately, whether LIVE EDIT is on or not.
They sit on the outline itself rather than at a fixed spot on screen, so
if you move a point the seed moves with its edge. **+ SEED** plants one
at a random place, and up to eight can be in play; past that the oldest
is dropped.

The four modes:

- **drip** — the outline runs downward in narrow drips, as wet paint does.
  Down is always down on screen, even while the figure spins.
- **dissolve** — the outline is eaten away grain by grain, spreading
  outward from the seed.
- **shatter** — the outline cracks near the seed, and the pieces fly
  apart, turn and fall.
- **fray** — the outline boils and frays near the seed.

**STATIC / GROW / LOOP** set how a seed develops over time. GROW (the
default) develops it over a few seconds and leaves it there; **grow
speed** sets how fast. LOOP develops it, holds, heals it and starts
again, which suits a piece left running on its own. STATIC has no
development at all: every seed is fully formed at once, and the
**amount** fader is the whole control. That is the one for performance:
put the oscillator or an audio band on **decay amount** and the outline
breaks up and pulls itself back together in time with the music.

**spread** is how far along the outline each seed reaches. **HEAL** puts
every seed back to the start, so the outline is whole and the decay plays
again (loading a pattern does the same). **CLEAR** removes the seeds.
**AUDIO HITS** plants a seed at a random place on every bass hit, so with
GROW on, each beat starts a new drip.

Seeds are saved with the pattern, along with the outline they belong to.
HEAL and "plant a seed" can be mapped to MIDI pads (see *Live actions*).
Every decay displacement has a fixed upper limit, and the outline is
re-spaced after it changes shape, so decay cannot bunch samples into a
parked beam. Anything pushed off the field is blanked, like any other
shape.

### Pattern bank

**Saving & loading** (left column, beside the visualiser): dial in a
look, type a name, hit SAVE (or press Enter). Click a pattern to load it
— this also puts its name in the field, so the edit workflow is load →
tweak → SAVE to overwrite. The × on each pattern deletes it (with
confirmation). Patterns capture every parameter and live in
`patterns.json` next to the scripts: plain JSON, atomic writes, safe to
hand-edit or keep in git. A few starter patterns ship with the project.

**Random pattern**: the 🎲 RANDOM PATTERN button invents a complete
pattern from all synth options except ILDA and vector (which need
external files) — random shape, ratios, colours, duplicator, oscillator
and audio routing, kept within musical ranges. It loads immediately
(respecting the transition mode); save it if you like it.

**Transitions**: the INSTANT / XFADE buttons set how pattern loads
behave. XFADE glides every parameter to the target over ~2 s with eased
motion — hue takes the short way around the wheel; discrete settings
(shape, mono, flips) switch at the midpoint. Grabbing a fader or CC
mid-fade takes that parameter out of the transition, so you always win.
Applies to browser clicks and MIDI-triggered patterns alike.

**MIDI learn**: the ♪ button on each pattern arms learn — hit a key on
your controller and that note now loads the pattern from anywhere. The
button shows the bound note (e.g. D2); click to re-learn, shift-click to
clear. Pattern bindings take priority over the built-in shape-select
notes and are stored with the pattern in `patterns.json`.

**Per-pattern PPS / points** (last column, under Parameters): optional per-pattern
overrides for scan rate and point count. Leave them blank to use the
system settings; enter a value to pin it to the next pattern you save.
Stored with the pattern and restored on load, cleared automatically by
patterns that don't set them, excluded from the random generator, and
intentionally not MIDI-mapped (they're setup values, not performance
controls). Useful when one pattern needs a slower scan for a complex
figure while the rest run fast.

### Live actions

**Pause / Stop spin** (Geometry panel): PAUSE freezes every time-driven
motion — spin, sweep, orbit, hue cycling, ILDA playback and in-flight
crossfades — while faders stay live, so you can pose a frame and adjust
it. STOP SPIN zeroes the spin rate and resets the figure upright. Both,
plus **BLANK**, are mappable to MIDI buttons (they fire on the press and
ignore the release, so a momentary pad toggles cleanly).

**Decay pads**: *decay: plant seed* and *decay: heal* in the MIDI mapping
table are buttons in the same way. One plants a decay seed at a random
place on the custom shape, the other heals the outline. With GROW on,
hitting the plant pad starts a new drip on every hit.

### Output safety: ARM and the brightness ceiling

Two controls sit together in the header, and they are the only things
standing between the render loop and a live beam.

**ARM / DISARM** is the output gate. The app always starts **disarmed**,
and nothing is emitted until you arm it — this is never remembered
between runs, however the last session ended. Arming asks for
confirmation; disarming never does, and takes effect on the very next
frame with no crossfade. You can also disarm with `.` in the preview
window (`shift-.` arms) or from a MIDI pad via the **DISARM laser**
action in the mapping table. The MIDI action is deliberately one-way: a
stray CC should never be able to arm a laser.

Note that "disarmed" does not mean the DAC goes quiet — it means it is
actively streaming darkness. A Helios that simply stops being fed repeats
its last frame forever, so silence would be the *less* safe state.

**MAX** is a hard ceiling on output brightness, applied at the very last
step before the DAC — after the scene, the mask, the geometry warp and
every other transform. Nothing upstream can exceed it: not a pattern
load, not audio modulation, not a MIDI knob. It defaults to **5%** and
persists in `settings.json`. It is separate from the `brightness` fader
in Colour & beam, which stays a purely creative control.

The header shows the ceiling but does **not** let you change it — it
turns amber above 5%, so a raised ceiling is visible at a glance without
being one stray click away from moving. Changing it lives in **Settings →
Brightness ceiling**, and raising it above 5% asks for confirmation.
**SET 5% (BRING-UP)** snaps it back.

On the LaserCube this is the only brightness limiter that exists — the
network protocol has no power-limit command, so there is no firmware cap
sitting downstream of a host-side bug.

At 5% on an 8-bit colour channel you have about 13 levels to play with —
plenty for aiming, coarse for content.

> **The ceiling is a creative limiter, not a safety interlock.** Neither
> it nor the ARM gate can help you against a crash, a driver bug or a
> stuck buffer. The key switch, aperture shutter, interlock loop, Remote
> Stop, proper eyewear and a controlled beam path are the actual safety
> layer, and they are mandatory regardless of what this software does.
> **[SAFETY.md](SAFETY.md)** covers all of this properly, including the
> operating procedure and the hardware bring-up checklist.

Behind these, and needing no attention from you: the output blanks on
every exit path — Ctrl-C, `kill`, an unhandled exception, or closing the
window — and a watchdog thread blanks the beam if the render loop ever
stops feeding it.

### Choosing an output device

**Settings → Laser output** picks where the beam goes: **none**, **Helios
DAC (USB)**, or **LaserCube (network)**. You can switch live, without
restarting, and the choice is remembered.

**Switching always disarms.** Arming is a statement about one particular
projector, so it is never carried across a device change — re-arm
deliberately, every time. If the new device can't be opened, output falls
back to none rather than leaving a dead device selected.

A remembered choice that fails to open at startup falls back to none with
a message. An explicit `--output` or `--laser` on the command line does
not: if you named a device, failing to open it is fatal, because starting
silently with no output would let you believe a laser is live when
nothing is connected.

**TEST DEVICE** queries the attached device and shows what it reports
about itself. It emits nothing, so it is safe to press at any time. A
LaserCube reports firmware, serial, model, connection type, temperature
and thermal warnings, interlock state, output state, power source, scan
rate and its maximum, buffer occupancy and its own packet-error count,
alongside our frame sent/dropped/error counters. A Helios reports device
count and link status — it has no temperature, interlock or power
telemetry to give, and the panel says so rather than showing blanks.

The LaserCube runs over Ethernet or WiFi; use **Ethernet**. Buffer levels
are unstable over WiFi and the app warns if it finds itself on it.
`--list-lasercubes` prints every unit it can find on the network.

### Settings

**Settings** (button in the header): a modal with runtime engine settings
— the audio input, points per frame, scan rate (pps), crossfade time, the
projector-orientation flips and whether the
[Performance](#performance) panel is shown, all adjustable live without
restarting —
plus projection geometry and the custom **MIDI mapping** table. Every
parameter is listed with its current binding; hit LEARN and move a
control to bind it. Custom bindings are highlighted, steal the CC from
whatever had it, and × returns a row to its default.

**Audio input** picks what the visuals listen to: *system default*, a line
in, a USB sound card, and on Linux also *what this computer plays*, for
music from the same machine. The **level** bar shows sound arriving and
**status** says which input is really in use. Plugged something in since the
app started? Press **LOOK FOR NEW INPUTS**. If the chosen input is missing,
the system default stands in and the app looks for the right one every 30
seconds. Windows and macOS don't list the computer's own sound as an input;
there it takes a loopback driver.

Each fader row also has an **encoder mode** for how its CC is
interpreted — important for rotary encoders:
- *abs* (default): value 0–127 maps straight to the range. Fine for real
  faders; with endless encoders the value jumps when you load a pattern
  and then touch the knob.
- *rel*: the encoder sends deltas, not positions — each turn nudges from
  wherever the value sits, so pattern loads never fight the knob.
  Auto-detects the two common signed encodings. Use this if your
  controller can send relative / "endless" output.
- *catch* (soft takeover): for absolute encoders that can't do relative.
  After a pattern sets a value, the knob is ignored until you turn it
  *past* that value, then it catches and tracks smoothly — no jump.
  Re-arms on every pattern load.

Everything here persists in `settings.json` — saved settings win over CLI
defaults on the next launch, so the Settings page is the durable config
and CLI flags seed the first run.

**About** (button in the header): shows the contents of `about.md`
rendered as Markdown, light grey on black — edit that file to keep your
own notes, cheat-sheets or credits with the synth.

## How it talks to the DAC

Classic Helios pipeline: `OpenDevices()` → poll `GetStatus()` until 1 →
`WriteFrame(dac, pps, flags, points, n)` with 12-bit X/Y + 8-bit RGBI
points. The DAC is double-buffered, so `write_frame()` blocking on
`GetStatus` naturally paces the render loop to the point clock — no
timers needed when the laser is running.

Everything bound for the DAC passes through `SafeOutput` in
`laser_output.py`, which owns the ARM gate, the brightness ceiling, the
watchdog and blanking on exit. `WriteFrame()` without
`HELIOS_FLAG_SINGLE_MODE` *repeats* its frame until the next one arrives,
which is why blanking writes a dark frame rather than merely calling
`Stop()` — a stopped-but-unblanked DAC sits there replaying whatever was
last sent.

`laser_output.py`, `helios.py` and `lasercube_output.py` are written to be
dropped into other projects unchanged, so they depend on nothing but numpy
and the standard library.

## Project layout

The Python modules and their data files all sit in the repo root, flat and
next to each other. That's deliberate, not untidy: several of them find
their data with `os.path.dirname(__file__)` (`about.md`, `patterns.json`,
`static/`, and the Helios shared library that `helios.py` loads), and the
PyInstaller bundle flattens to the same layout. Docs and helper scripts
live in `docs/` and `scripts/`.

- `laserx3.py` — main app (render loop, MIDI, audio, preview)
- `midibox.py` — the knob box: its protocol, default layout, labels and
  value echo (see [MIDIBOX.md](MIDIBOX.md))
- `laser_output.py` — output safety layer (ARM gate, brightness ceiling,
  watchdog, blank-on-exit); reusable in other projects unchanged
- `helios.py` — Helios DAC backend (USB, ctypes over libHeliosDacAPI)
- `lasercube_output.py` — LaserCube backend (network, pure Python UDP);
  `scripts/lasercube_sim.py` is a fake device for testing without hardware
- `webui.py` + `static/index.html` — browser control surface
- `static/monitor.html` — chrome-free output monitor page (`/monitor`)
- `patterns.py` + `patterns.json` — pattern bank storage (a few starter
  patterns included)
- `ilda.py` + `ilda/` — ILDA (.ild) import: parser and file library
  (an animated sample is included)
- `vectorise.py` — image/webcam vectoriser (needs opencv-python-headless)
- `text.py` — single-stroke vector font for the text shape
- `settings.py` + `settings.json` — persistent settings and custom MIDI
  CC map (created on first change)
- `geometry.py` — projection geometry correction (corner-pin + pincushion)
  and the alignment test pattern
- `mask.py` — polygon blanking mask applied to laser and monitor alike
- `perfstats.py` — render-loop timing for the Performance panel
- `masks.py` + `masks.json` — saved mask library (created on first save;
  venue-specific, so it's gitignored)
- `about.md` — free-text About page shown in the ABOUT modal (edit freely)
- `shapes.py` — shape oscillator engine
- `fluid.py` — the vortex simulation behind the `fluid` shape
- `fractal.py` — the `fractal` shape: Koch, tree, and the Mandelbrot
  equipotential tracer
- `creature.py` — the `creature` shape: the jellyfish and the eel
- `growth.py` — the differential growth simulation behind the `growth` shape
- `deform.py` — decay (drip, dissolve, shatter, fray) for the custom shape
- `helios.py` — ctypes wrapper for the Helios SDK
- `libHeliosDacAPI.so` — Helios SDK shared library, built for x86-64
  Linux (Ubuntu 24.04, libusb-1.0). Must sit beside `helios.py`, which
  loads it by path. Rebuild instructions in
  [INSTALL.md](INSTALL.md#rebuilding-libheliosdacapiso-if-the-prebuilt-one-doesnt-load).
- `pyinstaller.spec` + `.github/workflows/build.yml` — builds standalone
  executables for Ubuntu, Windows and macOS (see
  [INSTALL.md](INSTALL.md#prebuilt-executables))
- `docs/` — this manual, `INSTALL.md`, third-party licences, and the
  interface snapshot / app icon
- `scripts/` — `heliosdac.rules` (udev rule for non-root USB access),
  `install-udev.sh` (installs it) and `build_helios_lib.sh`
