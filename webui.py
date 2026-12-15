"""
webui.py — browser control surface for laserx3.

Runs an aiohttp server in a background thread:
  GET /    → static/index.html (single file, vanilla JS, works offline)
  GET /ws  → WebSocket

Server → client:
  binary frames (30 Hz):  uint16 n, uint8 bass, uint8 mid, uint8 high,
                          uint8 blanked, then n × (uint16 x, uint16 y,
                          uint8 r, uint8 g, uint8 b), little-endian
  JSON "state" (5 Hz):    {"type":"state","p":{...},"shapes":[...],
                           "fps":.., "midi":"..", "laser":bool,
                           "perf":{...} or null}  (perfstats.py, 1 Hz,
                                                   null while panel is off)

Client → server (JSON):
  {"type":"set","key":"size","value":0.8}
  {"type":"shape","index":2}
  {"type":"blank","value":true}
  {"type":"params_reset"}                    (master reset: all params to defaults)
  {"type":"setting","key":"mono_laser","value":1}       (monochrome projector)
  {"type":"setting","key":"mono_laser_colour","value":0} (0=red 1=green 2=blue)
  {"type":"setting","key":"perf_panel","value":1}       (Performance panel)
  {"type":"perf_reset"}                      (clear worst / late / drop counts)
  {"type":"arm","value":true}                (laser output gate; never persisted)
  {"type":"max_brightness","value":0.05}     (hard output ceiling, 0..1)
  {"type":"output","value":"helios"}         (switch backend; always disarms)
  {"type":"output_test"}                     (query device diagnostics)
  {"type":"pattern_save","name":"triad"}     (snapshots current params)
  {"type":"pattern_load","name":"triad"}
  {"type":"pattern_delete","name":"triad"}
  {"type":"xfade","value":true}              (pattern loads glide vs snap)
  {"type":"pattern_learn","name":"triad"}    (next MIDI note binds; resend to cancel)
  {"type":"pattern_unbind","name":"triad"}
  {"type":"ilda_select","name":"star.ild"}   (loads file, switches to ilda shape)
  {"type":"custom_points_set","points":[[x,y],...]}  (switches to custom shape)
  {"type":"deform_seeds_set","seeds":[u,...]}   decay seeds on the custom shape
  {"type":"deform_seed_add"}                    plant one at random
  {"type":"deform_heal"} / {"type":"deform_clear"}
  {"type":"geom_corners","corners":[8 floats]} {"type":"geom_pincushion","value":0.3}
  {"type":"geom_test","value":true} {"type":"geom_reset"}
  {"type":"mask_set","polys":[[[x,y],...],...],"invert":false}  (live mask edit)
  {"type":"mask_enable","value":true}
  {"type":"mask_save","name":"back wall"} {"type":"mask_load","name":"back wall"}
  {"type":"mask_delete","name":"back wall"}
  {"type":"audio_input","name":"..."}             "" = system default
  {"type":"audio_rescan"}                       look for newly plugged inputs
  {"type":"midi_box_resend"}                    knob box: send all labels again
  {"type":"midi_box_reset"}                     knob box: default layout
  {"type":"midi_box_switches","mode":"latching"}   or "momentary"
POST /upload_ilda (raw body + X-Filename header) adds a file to the library.
POST /upload_image (raw body) loads an image into the vectoriser.
  {"type":"vec_source","mode":"camera","device":0} | {"mode":"image"} | {"mode":"off"}
"""

import asyncio
import json
import os
import struct
import threading
import time

from shapes import SHAPE_NAMES
import vectorise
from geometry import GeometryCorrection, test_pattern
from mask import MaskFilter
from masks import MaskBank
from settings import SettingsStore
from ilda import IldaLibrary
from patterns import PatternBank

HERE = os.path.dirname(os.path.abspath(__file__))

#: Selectable output backends. "none" is a real choice, not an error state.
OUTPUT_KINDS = ("none", "helios", "lasercube")


class WebUI:
    def __init__(self, engine, port=8080, host="0.0.0.0", downsample=2,
                 bank=None, ilda_lib=None, vec=None, settings=None,
                 midi=None, geom=None, mask=None, mask_bank=None,
                 audio=None):
        self.engine = engine
        self.port = port
        self.host = host
        self.downsample = max(1, downsample)
        self.status = {"fps": 0.0, "laser": False}
        self.bank = bank or PatternBank(os.path.join(HERE, "patterns.json"))
        self.ilda = ilda_lib or IldaLibrary(os.path.join(HERE, "ilda"))
        self.vec = vec or vectorise.VectorSource(engine)
        self.settings = settings or SettingsStore(
            os.path.join(HERE, "settings.json"))
        self.midi = midi
        self.audio = audio
        self.geom = geom or GeometryCorrection()
        self.mask = mask or MaskFilter()
        self.mask_bank = mask_bank or MaskBank(
            os.path.join(HERE, "masks.json"))
        self.out = None              # SafeOutput; attached once it exists
        self.make_backend = None     # callable(kind) -> backend, from laserx3
        self.out_error = None        # last output-switch failure, for the UI
        self.diag = None             # last diagnostics run, for the UI
        self.diag_t = 0.0
        self.perf = None             # PerfStats; attached by the render loop
        self._midi_ports = []
        self._midi_ports_t = 0.0
        self._latest = None          # packed frame bytes
        self._lock = threading.Lock()
        self._loop = None
        self._clients = set()        # touched only from server thread
        # The bind happens on the worker thread, so the main thread needs a
        # way to find out whether it worked before it tells anyone the URL.
        # PACKAGING.md: a window saying "running" over a server that failed
        # to start is worse than no window.
        self.ready = threading.Event()
        self.bind_error = None
        t = threading.Thread(target=self._run, daemon=True)
        t.start()

    # ------------------------------------------------ main-thread side
    def publish(self, frame, audio, fps):
        """Called from the render loop. Packs and stores the latest frame."""
        self.status["fps"] = fps
        ds = frame[::self.downsample]
        n = len(ds)
        bands = [0, 0, 0]
        if audio:
            bands = [int(min(1.0, audio[k]) * 255)
                     for k in ("bass", "mid", "high")]
        buf = bytearray(struct.pack("<H4B", n, *bands,
                                    1 if self.engine.blanked else 0))
        pts = struct.pack(f"<{'HHBBB' * n}",
                          *(int(v) for row in ds for v in
                            (row[0], row[1], row[2], row[3], row[4])))
        buf += pts
        with self._lock:
            self._latest = bytes(buf)

    # ------------------------------------------------ server thread side
    def _run(self):
        from aiohttp import web

        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)

        async def index(request):
            # no-cache, not no-store: the browser may keep the file and
            # revalidate (a cheap 304), but must never serve it without
            # asking. Without this there is no Cache-Control at all, so
            # browsers apply a heuristic freshness window from Last-Modified
            # and will happily show a *previous version's* page after an
            # upgrade — which is exactly how a new Settings section appears
            # to be missing from a fresh build.
            return web.FileResponse(
                os.path.join(HERE, "static", "index.html"),
                headers={"Cache-Control": "no-cache"})

        async def monitor(request):
            """Chrome-free beam view for a second screen — reads the same
            binary frame stream as the control surface."""
            return web.FileResponse(
                os.path.join(HERE, "static", "monitor.html"),
                headers={"Cache-Control": "no-cache"})

        async def about(request):
            path = os.path.join(HERE, "about.md")
            try:
                with open(path, encoding="utf-8") as f:
                    text = f.read()
            except OSError:
                text = "# About\n\n(Create about.md next to the scripts.)"
            return web.json_response({"text": text})

        async def ws_handler(request):
            ws = web.WebSocketResponse(heartbeat=20)
            await ws.prepare(request)
            self._clients.add(ws)
            try:
                async for msg in ws:
                    if msg.type == web.WSMsgType.TEXT:
                        self._apply(json.loads(msg.data))
            finally:
                self._clients.discard(ws)
            return ws

        async def broadcaster(app):
            frame_dt, state_dt, since_state = 1 / 30, 0.2, 0.0
            while True:
                await asyncio.sleep(frame_dt)
                with self._lock:
                    latest = self._latest
                dead = []
                if latest and self._clients:
                    for ws in self._clients:
                        try:
                            await ws.send_bytes(latest)
                        except Exception:
                            dead.append(ws)
                since_state += frame_dt
                if since_state >= state_dt and self._clients:
                    since_state = 0.0
                    # port scan is not free — refresh at most every 2 s
                    # (the MIDI service thread rescans for hot-plug anyway;
                    # its list is reused rather than scanning twice)
                    if time.time() - self._midi_ports_t > 2.0:
                        self._midi_ports_t = time.time()
                        if self.midi:
                            self._midi_ports = list(self.midi.ports)
                    msg = json.dumps({
                        "type": "state",
                        "p": {k: v for k, v in self.engine.p.items()},
                        "shapes": SHAPE_NAMES,
                        "blanked": self.engine.blanked,
                        "patterns": self.bank.names(),
                        "bindings": self.bank.bindings(),
                        "learn": self.bank.learn_target,
                        "xfade": self.engine.xfade,
                        "paused": self.engine.paused,
                        "safety": {
                            "armed": bool(self.out and self.out.armed),
                            "cap": (self.out.max_brightness
                                    if self.out else 1.0),
                            "backend": self.out.name if self.out else "none",
                            "kinds": list(OUTPUT_KINDS),
                            "error": self.out_error,
                            "info": getattr(self.out.backend, "info", None)
                                    if self.out else None,
                            "diag": self.diag,
                            "diag_t": self.diag_t,
                        },
                        "audio": self.audio.state() if self.audio else None,
                        "midi": {
                            "port": self.midi.port_name if self.midi
                                    else "none",
                            "ports": self._midi_ports,
                            "active": self.midi.active() if self.midi
                                      else False,
                            "count": self.midi.msg_count if self.midi
                                     else 0,
                            "box": self.midi.box_state() if self.midi
                                   else {"on": False},
                        },
                        "cc_map": {k: c for c, (k, _l, _h) in
                                   __import__("laserx3").build_cc_map(
                                       self.settings.custom_cc).items()},
                        "cc_custom": dict(self.settings.custom_cc),
                        "cc_mode": dict(self.settings.cc_mode),
                        "midi_learn_param": self.settings.learn_param,
                        "geom": {
                            "corners": list(self.geom.corners),
                            "pincushion": self.geom.pincushion,
                            "test": self.engine.test_frame is not None,
                        },
                        "mask": {
                            "on": self.mask.enabled,
                            "invert": self.mask.invert,
                            "polys": self.mask.polys,
                            "name": self.mask.name,
                            "saved": self.mask_bank.names(),
                        },
                        "settings": {
                            "points": self.engine.n_points,
                            "pps": getattr(self.engine, "pps", 30000),
                            "hw_flip_x": getattr(self.engine, "hw_flip_x", True),
                            "hw_flip_y": getattr(self.engine, "hw_flip_y", False),
                            "mono_laser": getattr(self.engine, "mono_laser", False),
                            "mono_laser_colour": getattr(
                                self.engine, "mono_laser_colour", "r"),
                            "mono_laser_ttl": getattr(
                                self.engine, "mono_laser_ttl", True),
                            "mono_laser_thresh": getattr(
                                self.engine, "mono_laser_thresh", 0.5),
                            "xfade_time": self.engine.xfade_time,
                            "perf_panel": bool(
                                self.settings.get("perf_panel", True)),
                        },
                        # only shipped while the panel is on: nobody reads it
                        # otherwise, and it changes every second
                        "perf": (self.perf.snapshot
                                 if self.perf and
                                 self.settings.get("perf_panel", True)
                                 else None),
                        "ilda_files": self.ilda.names(),
                        "ilda_file": self.engine.ilda_name,
                        "text": self.engine.text_str,
                        "text_style": self.engine.text_style,
                        "custom_points": self.engine.custom_points,
                        "deform_seeds": [u for u, _a in
                                         self.engine.deform_seeds],
                        "override": {
                            "pps": self.engine.pattern_pps,
                            "points": self.engine.pattern_points,
                        },
                        "vec": {"mode": self.vec.mode,
                                "device": self.vec.device,
                                "status": self.vec.status,
                                "cameras": vectorise.cameras(),
                                "have_image": self.vec._image is not None},
                        **self.status,
                    })
                    for ws in self._clients:
                        try:
                            await ws.send_str(msg)
                        except Exception:
                            dead.append(ws)
                for ws in dead:
                    self._clients.discard(ws)

        async def start_bg(app):
            app["bg"] = asyncio.ensure_future(broadcaster(app))

        async def upload_ilda(request):
            name = request.headers.get("X-Filename", "upload.ild")
            try:
                data = await request.read()
                safe, nframes = self.ilda.add(name, data)
            except ValueError as e:
                return web.json_response({"ok": False, "error": str(e)},
                                         status=400)
            except Exception as e:
                return web.json_response({"ok": False, "error": repr(e)},
                                         status=500)
            return web.json_response({"ok": True, "name": safe,
                                      "frames": nframes})

        async def upload_image(request):
            import numpy as _np
            if not vectorise.HAVE_CV2:
                return web.json_response(
                    {"ok": False, "error": "opencv not installed on the "
                     "synth machine - pip install opencv-python-headless"},
                    status=400)
            try:
                data = await request.read()
                import cv2 as _cv2
                img = _cv2.imdecode(_np.frombuffer(data, _np.uint8),
                                    _cv2.IMREAD_COLOR)
                if img is None:
                    raise ValueError("not a decodable image")
                self.vec.set_image(img)
                from shapes import SHAPE_NAMES as _SN
                self.engine.set_param("shape", _SN.index("vector"))
            except ValueError as e:
                return web.json_response({"ok": False, "error": str(e)},
                                         status=400)
            except Exception as e:
                return web.json_response({"ok": False, "error": repr(e)},
                                         status=500)
            return web.json_response({"ok": True})

        app = web.Application(client_max_size=25 * 1024 * 1024)
        app.router.add_post("/upload_image", upload_image)
        app.router.add_get("/", index)
        app.router.add_get("/monitor", monitor)
        app.router.add_get("/about", about)
        app.router.add_get("/ws", ws_handler)
        app.router.add_post("/upload_ilda", upload_ilda)
        app.on_startup.append(start_bg)

        runner = web.AppRunner(app, access_log=None)
        try:
            self._loop.run_until_complete(runner.setup())
            site = web.TCPSite(runner, self.host, self.port)
            self._loop.run_until_complete(site.start())
        except OSError as e:
            # Almost always another copy of this app already running. Say
            # that, rather than leaving a daemon thread to die quietly while
            # the window advertises a URL that answers nothing.
            self.bind_error = (f"port {self.port} is busy — is another copy "
                               f"already running? ({e.strerror or e})")
            print(f"[web] {self.bind_error}")
            self.ready.set()
            return
        self.ready.set()
        print(f"[web] control surface at http://laserx3:{self.port} "
              f"(or http://localhost:{self.port}; reachable on your LAN too)")
        self._loop.run_forever()

    def _save_mask_state(self):
        """Persist the live mask so it survives a restart (same treatment
        the geometry corners get)."""
        self.settings.set("mask", self.mask.state())

    def _apply(self, msg):
        p = self.engine.p
        t = msg.get("type")
        if t == "set" and msg.get("key") in p:
            key, val = msg["key"], float(msg["value"])
            if key == "shape":
                return
            self.engine.set_param(key, val)
        elif t == "shape":
            idx = int(msg.get("index", 0))
            if 0 <= idx < len(SHAPE_NAMES):
                p["shape"] = idx
        elif t == "params_reset":
            # master reset — every parameter back to factory defaults
            self.engine.reset_params()
        elif t == "blank":
            self.engine.blanked = bool(msg.get("value"))
        elif t == "arm":
            # Arm state is deliberately never persisted: every start is
            # disarmed, no matter how the last session ended.
            if self.out:
                self.out.set_armed(bool(msg.get("value")))
        elif t == "max_brightness":
            if self.out:
                self.out.set_max_brightness(msg.get("value", 0.05))
                self.settings.set("max_brightness", self.out.max_brightness)
        elif t == "output":
            # Switching the output device always disarms — see
            # SafeOutput.swap_backend. The choice persists; the arm state
            # never does.
            kind = str(msg.get("value", "none"))
            if self.out and self.make_backend and kind in OUTPUT_KINDS:
                ok, why = self.out.swap_backend(
                    lambda: self.make_backend(kind), kind)
                self.settings.set("output", kind if ok else "none")
                self.status["laser"] = ok and kind != "none"
                self.out_error = None if ok else why
                self.diag = None
        elif t == "output_test":
            # Read-only device query. Emits nothing, so it is safe to press
            # at any time, armed or not.
            if self.out:
                try:
                    self.diag = [list(r) for r in self.out.diagnostics()]
                except Exception as e:
                    self.diag = [["error", str(e), "bad"]]
                self.diag_t = time.time()
        elif t == "pattern_save":
            self.bank.save(
                msg.get("name", ""), dict(p),
                ilda_file=self.engine.ilda_name or None,
                extra={
                    "text": self.engine.text_str or None,
                    "text_style": self.engine.text_style,
                    "pps": self.engine.pattern_pps,
                    "points": self.engine.pattern_points,
                    "custom_points": self.engine.custom_points or None,
                    "deform_seeds": [u for u, _a in self.engine.deform_seeds]
                    if self.engine.custom_points else None,
                })
        elif t == "pattern_load":
            self.bank.apply_entry(msg.get("name", ""), self.engine,
                                  self.ilda)
        elif t == "pattern_delete":
            self.bank.delete(msg.get("name", ""))
        elif t == "pattern_random":
            from shapes import ShapeEngine as _SE
            rp = _SE.random_params()
            # random never sets per-pattern PPS/points overrides
            self.engine.pattern_pps = None
            self.engine.pattern_points = None
            self.engine.apply_params(rp)
        elif t == "text_set":
            self.engine.set_text(msg.get("text", ""),
                                 int(msg.get("style", 0)))
            from shapes import SHAPE_NAMES as _SN
            self.engine.set_param("shape", _SN.index("text"))
        elif t == "custom_points_set":
            pts = msg.get("points", [])
            if isinstance(pts, list):
                self.engine.set_custom_points(pts)
                from shapes import SHAPE_NAMES as _SN
                self.engine.set_param("shape", _SN.index("custom"))
        elif t == "deform_seeds_set":
            seeds = msg.get("seeds", [])
            if isinstance(seeds, list):
                self.engine.set_deform_seeds(
                    [float(u) for u in seeds
                     if isinstance(u, (int, float))])
        elif t == "deform_seed_add":
            self.engine.add_deform_seed()
        elif t == "deform_heal":
            self.engine.deform_heal()
        elif t == "deform_clear":
            self.engine.clear_deform()
        elif t == "pattern_override":
            # per-pattern PPS/points; empty/null clears back to system
            v = msg.get("pps")
            self.engine.pattern_pps = int(v) if v else None
            v = msg.get("points")
            self.engine.pattern_points = int(v) if v else None
        elif t == "xfade":
            self.engine.xfade = bool(msg.get("value"))
        elif t == "pattern_learn":
            name = msg.get("name", "")
            self.bank.learn_target = None if self.bank.learn_target == name                 else (name if name in self.bank.patterns else None)
        elif t == "pattern_unbind":
            self.bank.bind(msg.get("name", ""), None)
        elif t == "pause":
            self.engine.paused = bool(msg.get("value"))
        elif t == "stop_spin":
            self.engine.set_param("spin", 0.5)
            self.engine.rot = 0.0
        elif t == "midi_port":
            if self.midi:
                name = msg.get("name", "")
                if self.midi.open_port(name):
                    self.settings.set("midi_port", name)
        elif t == "audio_input":
            if self.audio:
                name = str(msg.get("name") or "")
                self.settings.set("audio_input", name)
                self.audio.select(name)
        elif t == "audio_rescan":
            if self.audio:
                self.audio.rescan()
        elif t == "midi_learn_cc":
            param = msg.get("param", "")
            import laserx3 as _ls
            # the allowlist, not engine.p: arm and the ceiling are not in
            # it, and nothing outside it can be learned (docs/SAFETY.md)
            valid = param in _ls.MIDI_ALLOWED
            self.settings.learn_param = None \
                if self.settings.learn_param == param \
                else (param if valid else None)
        elif t == "midi_unmap":
            param = msg.get("param", "")
            self.settings.unmap(param)
            import midibox
            self.settings.update("box_map",
                                 lambda o: midibox.unbind(o, param), {})
        elif t == "midi_box_resend":
            if self.midi:
                self.midi.box_resend()
        elif t == "midi_box_reset":
            self.settings.set("box_map", {})
            print("[midibox] layout back to defaults")
        elif t == "midi_box_switches":
            mode = msg.get("mode")
            if mode in ("momentary", "latching"):
                self.settings.set("box_switches", mode)
        elif t == "midi_mode":
            self.settings.set_mode(msg.get("param", ""),
                                   msg.get("mode", "absolute"))
        elif t == "geom_corners":
            c = msg.get("corners", [0.0] * 8)
            if isinstance(c, list) and len(c) == 8:
                self.geom.set_corners(c)
                self.settings.set("corners", list(self.geom.corners))
        elif t == "geom_pincushion":
            self.geom.set_pincushion(float(msg.get("value", 0.0)))
            self.settings.set("pincushion", self.geom.pincushion)
        elif t == "geom_reset":
            self.geom.reset()
            self.settings.set("corners", [0.0] * 8)
            self.settings.set("pincushion", 0.0)
        elif t == "mask_set":
            polys = msg.get("polys", [])
            if isinstance(polys, list):
                self.mask.set_polys(polys, msg.get("invert"))
                self.mask.name = None   # hand-edited: no longer a saved mask
                self._save_mask_state()
        elif t == "mask_enable":
            self.mask.enabled = bool(msg.get("value"))
            self._save_mask_state()
        elif t == "mask_save":
            name = msg.get("name", "")
            if self.mask_bank.save(name, self.mask.polys, self.mask.invert):
                self.mask.name = str(name).strip()[:32]
                self._save_mask_state()
        elif t == "mask_load":
            name = msg.get("name", "")
            entry = self.mask_bank.entry(name)
            if entry:
                self.mask.set_polys(entry["polys"], entry.get("invert", False))
                self.mask.name = name
                self._save_mask_state()
        elif t == "mask_delete":
            name = msg.get("name", "")
            if self.mask_bank.delete(name) and self.mask.name == name:
                self.mask.name = None
                self._save_mask_state()
        elif t == "geom_test":
            self.engine.test_frame = test_pattern(self.engine.n_points)                 if msg.get("value") else None
        elif t == "setting":
            key, val = msg.get("key"), msg.get("value")
            if key == "points":
                self.engine.n_points = int(max(100, min(3000, val)))
                self.settings.set("points", self.engine.n_points)
            elif key == "pps":
                self.engine.pps = int(max(5000, min(65535, val)))
                self.settings.set("pps", self.engine.pps)
            elif key == "xfade_time":
                self.engine.xfade_time = float(max(0.1, min(10.0, val)))
                self.settings.set("xfade_time", self.engine.xfade_time)
            elif key == "mono_laser_thresh":
                v = float(max(0.0, min(1.0, val)))
                self.engine.mono_laser_thresh = v
                self.settings.set("mono_laser_thresh", v)
            elif key == "perf_panel":
                self.settings.set("perf_panel", bool(val))
            elif key in ("hw_flip_x", "hw_flip_y", "mono_laser",
                         "mono_laser_ttl"):
                setattr(self.engine, key, bool(val))
                self.settings.set(key, bool(val))
            elif key == "mono_laser_colour":
                # the wire carries an index so the message stays numeric
                # like every other setting; anything else falls back to red
                from laserx3 import MONO_LASER_COLOURS
                i = int(val)
                col = (MONO_LASER_COLOURS[i]
                       if 0 <= i < len(MONO_LASER_COLOURS) else "r")
                self.engine.mono_laser_colour = col
                self.settings.set("mono_laser_colour", col)
        elif t == "perf_reset":
            if self.perf:
                self.perf.reset()
        elif t == "vec_source":
            mode = msg.get("mode", "off")
            self.vec.set_mode(mode, msg.get("device"))
            if mode in ("camera", "image"):
                from shapes import SHAPE_NAMES as _SN
                self.engine.set_param("shape", _SN.index("vector"))
        elif t == "ilda_select":
            name = msg.get("name", "")
            frames = self.ilda.frames(name) if name else None
            if frames:
                self.engine.set_ilda(frames, name)
                from shapes import SHAPE_NAMES as _SN
                self.engine.set_param("shape", _SN.index("ilda"))
