"""work\\preview.html: watch the mouth against the sound and fix it by clicking.

The page is a single file that opens in any web browser straight from the shot
folder. It plays the shot's audio, draws the character with the current mouth,
shows every mouth change on a timeline (with the dips in the voice marked as
likely closures), lets you change, add, move or delete changes, and saves a
cues_override.tsv for the next run. Nothing is uploaded; it needs no internet.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from urllib.parse import quote

from . import MOUTH_SHAPES, __version__
from .cues import Cue, identity_header

MOUTH_NAMES = {
    "A": "closed (M, B, P)", "B": "slightly open (K, S, T, EE)", "C": "open (EH, AE)",
    "D": "wide open (AA)", "E": "rounded (AO, ER)", "F": "puckered (UW, OW, W)",
    "G": "teeth on lip (F, V)", "H": "tongue up (L)", "X": "rest",
}


def _rel(target: Path, start: Path) -> str:
    rel = os.path.relpath(target, start).replace(os.sep, "/")
    return "/".join(quote(part) for part in rel.split("/"))


def page_data(shot, cues: list[Cue], report, duration: float, html_path: Path, audio_path: Path,
              song_sha256: str = "") -> dict:
    base = html_path.parent
    from PIL import Image  # local import keeps this module light for the tests that only read the logic
    with Image.open(shot.character) as im:
        cw, ch = im.size
    mouth_sizes = {}
    for s, p in shot.mouths.items():
        with Image.open(p) as im:
            mouth_sizes[s] = im.size
    return {
        "version": __version__,
        "shot": shot.folder.name,
        "header": identity_header(song_sha256, shot.start) if song_sha256 else "",
        "fps": shot.fps,
        "duration": round(duration, 4),
        "start_frame_in_song": round(shot.start * shot.fps),
        "audio": _rel(audio_path, base),
        "character": {"src": _rel(shot.character, base), "w": cw, "h": ch},
        "mouth": {"x": shot.mouth_x, "y": shot.mouth_y, "scale": shot.mouth_scale, "anchor": shot.mouth_anchor},
        "mouths": {s: {"src": _rel(p, base), "w": mouth_sizes[s][0], "h": mouth_sizes[s][1]}
                   for s, p in shot.mouths.items()},
        "names": MOUTH_NAMES,
        "cues": [[round(c.start, 4), c.shape] for c in cues],
        "dips": [{"frame": d.frame, "depth": d.depth_db,
                  "added": any(d.frame == u.frame for u in report.inserted)} for d in report.dips],
        "expected_closures": report.expected_closures,
    }


def write(shot, cues: list[Cue], report, duration: float, html_path: Path, audio_path: Path,
          song_sha256: str = "") -> Path:
    data = page_data(shot, cues, report, duration, html_path, audio_path, song_sha256)
    html = TEMPLATE.replace("/*DATA*/null", json.dumps(data).replace("</", "<\\/"))
    with open(html_path, "x", encoding="utf-8") as f:
        f.write(html)
    return html_path


# The logic between LOGIC-START and LOGIC-END is plain JavaScript with no page
# access, so the tests run it in Node.
TEMPLATE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>Lip Sync Studio preview</title>
<style>
 body{font:14px system-ui,sans-serif;margin:0;background:#1d1f24;color:#e8e8e8}
 header{padding:10px 14px;background:#2a2d34}
 h1{font-size:16px;margin:0}
 .row{display:flex;gap:14px;padding:10px 14px;flex-wrap:wrap;align-items:flex-start}
 canvas#pic{background:#000;max-width:100%;height:auto;border:1px solid #444}
 #tl{position:relative;height:74px;background:#111;overflow-x:auto;overflow-y:hidden;border:1px solid #444;margin:0 14px;cursor:pointer}
 #lane{position:relative;height:74px}
 .cue{position:absolute;top:22px;height:40px;border-right:1px solid #000;box-sizing:border-box;font-weight:bold;
      color:#000;text-align:left;padding-left:2px;overflow:hidden;font-size:12px}
 .cue.sel{outline:3px solid #fff;z-index:2}
 .dip{position:absolute;top:2px;width:0;height:18px;border-left:2px solid #ff8c1a}
 .dip.added{border-left-color:#4cd964}
 #head{position:absolute;top:0;width:2px;height:74px;background:#fff;z-index:3;pointer-events:none}
 button{background:#3b3f49;color:#eee;border:1px solid #555;border-radius:4px;padding:5px 9px;margin:2px;cursor:pointer}
 button.on{background:#6b8cff;color:#000}
 textarea{width:100%;height:120px;background:#111;color:#ddd;font:12px monospace}
 .panel{background:#2a2d34;padding:10px;border-radius:6px;min-width:280px;max-width:520px}
 small{color:#aaa}
</style></head><body>
<header><h1>Lip Sync Studio preview: <span id="shotname"></span></h1>
<small>Space plays and pauses. Click the timeline to jump; click a block to pick it. Keys A-H and X change the picked block.
Orange marks are dips in the voice (likely M, B or P, or a breath); green ones already have the lips closed.</small></header>
<div class="row">
 <canvas id="pic" width="640" height="360"></canvas>
 <div class="panel">
  <div><button id="play">Play</button> <button id="slow">Half speed: off</button>
   <span id="clock">0:00.00</span> <small id="frame"></small></div>
  <div style="margin-top:8px">Picked change: <b id="seltext">none</b></div>
  <div id="shapes"></div>
  <div><button id="add">Add a change at the playhead</button><button id="del">Delete picked change</button></div>
  <div><button id="early">Move picked 1 frame earlier</button><button id="late">Move picked 1 frame later</button></div>
  <div style="margin-top:8px"><button id="save">Save cues_override.tsv</button> <small id="closures"></small></div>
  <small>Saving downloads the file. Put it in the shot folder (next to shot.json) and run the shot again (your old video is kept);
  with that file there, Lip Sync Studio uses your timing exactly.</small>
 </div>
</div>
<div id="tl"><div id="lane"><div id="head"></div></div></div>
<div class="row"><div style="flex:1"><small>The same timing as text (you can copy it from here too):</small>
<textarea id="tsv" readonly></textarea></div></div>
<audio id="aud" preload="auto"></audio>
<script>
const DATA = /*DATA*/null;
/*LOGIC-START*/
var LSS = (function () {
  function frameOf(t, fps) { return Math.round(t * fps); }
  function sorted(cues) { return cues.slice().sort(function (a, b) { return a[0] - b[0]; }); }
  function indexAt(cues, t) {
    var i = 0;
    for (var k = 0; k < cues.length; k++) { if (cues[k][0] <= t + 1e-9) i = k; else break; }
    return i;
  }
  function shapeAt(cues, t) { return cues.length ? cues[indexAt(cues, t)][1] : "X"; }
  function setShape(cues, i, shape) { var c = cues.map(function (x) { return x.slice(); }); c[i][1] = shape; return c; }
  function addAt(cues, t, fps) {
    var f = frameOf(t, fps), tt = f / fps;
    for (var k = 0; k < cues.length; k++) if (frameOf(cues[k][0], fps) === f) return { cues: cues, index: k };
    var c = sorted(cues.concat([[tt, shapeAt(cues, tt)]]));
    return { cues: c, index: indexAt(c, tt) };
  }
  function remove(cues, i) {
    if (i <= 0 || i >= cues.length) return cues;   // the first change (time 0) always stays
    return cues.slice(0, i).concat(cues.slice(i + 1));
  }
  function nudge(cues, i, frames, fps) {
    if (i <= 0 || i >= cues.length) return cues;
    var f = frameOf(cues[i][0], fps) + frames;   // whole frames: the stored times are rounded
    if (f <= frameOf(cues[i - 1][0], fps) || (i + 1 < cues.length && f >= frameOf(cues[i + 1][0], fps))) return cues;
    var c = cues.map(function (x) { return x.slice(); }); c[i][0] = f / fps; return c;
  }
  function toTSV(cues, header) {   // the header says which piece of the song this timing belongs to
    return (header || "") + cues.map(function (c) { return c[0].toFixed(3) + "\t" + c[1]; }).join("\n") + "\n";
  }
  function closures(cues) { var n = 0; for (var k = 0; k < cues.length; k++) if (cues[k][1] === "A") n++; return n; }
  return { frameOf: frameOf, indexAt: indexAt, shapeAt: shapeAt, setShape: setShape, addAt: addAt,
           remove: remove, nudge: nudge, toTSV: toTSV, closures: closures };
})();
if (typeof module !== "undefined") module.exports = LSS;
/*LOGIC-END*/
if (typeof document !== "undefined" && DATA) (function () {
  var COLORS = { A: "#ff6b6b", B: "#ffd166", C: "#06d6a0", D: "#4cc9f0", E: "#b392f0", F: "#f4a261",
                 G: "#90be6d", H: "#f28482", X: "#777" };
  var cues = DATA.cues.map(function (c) { return [c[0], c[1]]; }), sel = 0, PX = 120;  // pixels per second
  var saved = LSS.toTSV(cues, DATA.header);   // what is safe already: the run's own timing, then each saved file
  var aud = document.getElementById("aud"), pic = document.getElementById("pic"), g = pic.getContext("2d");
  var lane = document.getElementById("lane"), head = document.getElementById("head"), tl = document.getElementById("tl");
  document.getElementById("shotname").textContent = DATA.shot;
  aud.src = DATA.audio;
  function picture(src) {
    var im = new Image();
    if (/\/previous\/[^\/]+\/work\/[^\/]*$/.test(location.pathname))   // an archived page: its pictures are two folders up
      im.onerror = function () { im.onerror = null; im.src = "../../" + src; };
    im.src = src; return im;
  }
  var ch = picture(DATA.character.src);
  var mouths = {};
  Object.keys(DATA.mouths).forEach(function (s) { mouths[s] = picture(DATA.mouths[s].src); });
  var sc = Math.min(1, 1280 / DATA.character.w);
  pic.width = Math.round(DATA.character.w * sc); pic.height = Math.round(DATA.character.h * sc);
  function draw() {
    var t = aud.currentTime, s = LSS.shapeAt(cues, t), m = DATA.mouths[s], mo = DATA.mouth;
    g.clearRect(0, 0, pic.width, pic.height);
    if (ch.naturalWidth) g.drawImage(ch, 0, 0, pic.width, pic.height);
    var w = m.w * mo.scale, h = m.h * mo.scale;
    var x = mo.anchor === "center" ? mo.x - w / 2 : mo.x, y = mo.anchor === "center" ? mo.y - h / 2 : mo.y;
    if (mouths[s].naturalWidth) g.drawImage(mouths[s], x * sc, y * sc, w * sc, h * sc);
    var f = LSS.frameOf(t, DATA.fps);
    var secs = t % 60;
    document.getElementById("clock").textContent = Math.floor(t / 60) + ":" + (secs < 10 ? "0" : "") + secs.toFixed(2);
    document.getElementById("frame").textContent = "shot frame " + f + ", song frame " + (f + DATA.start_frame_in_song) +
      ", mouth " + s + " (" + DATA.names[s] + ")";
    head.style.left = (t * PX) + "px";
  }
  function build() {
    lane.querySelectorAll(".cue,.dip").forEach(function (e) { e.remove(); });
    lane.style.width = Math.ceil(DATA.duration * PX) + "px";
    cues.forEach(function (c, i) {
      var end = i + 1 < cues.length ? cues[i + 1][0] : DATA.duration, d = document.createElement("div");
      d.className = "cue" + (i === sel ? " sel" : ""); d.style.left = (c[0] * PX) + "px";
      d.style.width = Math.max(2, (end - c[0]) * PX) + "px"; d.style.background = COLORS[c[1]]; d.textContent = c[1];
      d.title = c[1] + ": " + DATA.names[c[1]] + " at " + c[0].toFixed(3) + "s";
      d.onclick = function (ev) { ev.stopPropagation(); sel = i; aud.currentTime = c[0] + 0.001; build(); draw(); };
      lane.appendChild(d);
    });
    DATA.dips.forEach(function (dp) {
      var d = document.createElement("div"); d.className = "dip" + (dp.added ? " added" : "");
      d.style.left = (dp.frame / DATA.fps * PX) + "px"; d.title = "dip of " + dp.depth + " dB"; lane.appendChild(d);
    });
    var c = cues[sel];
    document.getElementById("seltext").textContent = c ? c[1] + " (" + DATA.names[c[1]] + ") at " + c[0].toFixed(3) + "s" : "none";
    document.getElementById("tsv").value = LSS.toTSV(cues, DATA.header);
    var exp = DATA.expected_closures === null ? "" : " (lyrics suggest about " + DATA.expected_closures + ")";
    document.getElementById("closures").textContent = "Closed-lip changes: " + LSS.closures(cues) + exp;
  }
  var box = document.getElementById("shapes");
  Object.keys(DATA.names).forEach(function (s) {
    var b = document.createElement("button"); b.textContent = s; b.title = DATA.names[s];
    b.style.background = COLORS[s]; b.style.color = "#000";
    b.onclick = function () { cues = LSS.setShape(cues, sel, s); build(); draw(); }; box.appendChild(b);
  });
  tl.onclick = function (ev) {
    var r = lane.getBoundingClientRect(); aud.currentTime = Math.max(0, (ev.clientX - r.left) / PX);
    sel = LSS.indexAt(cues, aud.currentTime); build(); draw();
  };
  document.getElementById("play").onclick = function () { aud.paused ? aud.play() : aud.pause(); };
  document.getElementById("slow").onclick = function () {
    aud.playbackRate = aud.playbackRate === 1 ? 0.5 : 1;
    this.textContent = "Half speed: " + (aud.playbackRate === 1 ? "off" : "on"); this.classList.toggle("on");
  };
  document.getElementById("add").onclick = function () { var r = LSS.addAt(cues, aud.currentTime, DATA.fps); cues = r.cues; sel = r.index; build(); draw(); };
  document.getElementById("del").onclick = function () { cues = LSS.remove(cues, sel); sel = Math.max(0, sel - 1); build(); draw(); };
  document.getElementById("early").onclick = function () { cues = LSS.nudge(cues, sel, -1, DATA.fps); build(); draw(); };
  document.getElementById("late").onclick = function () { cues = LSS.nudge(cues, sel, 1, DATA.fps); build(); draw(); };
  document.getElementById("save").onclick = function () {
    var a = document.createElement("a");
    saved = LSS.toTSV(cues, DATA.header);
    a.href = URL.createObjectURL(new Blob([saved], { type: "text/tab-separated-values" }));
    a.download = "cues_override.tsv"; document.body.appendChild(a); a.click(); a.remove();
  };
  document.addEventListener("keydown", function (ev) {
    if (ev.target.tagName === "TEXTAREA" || ev.ctrlKey || ev.metaKey || ev.altKey) return;  // Ctrl+C, Ctrl+F and the like belong to the browser
    if (ev.code === "Space") { ev.preventDefault(); aud.paused ? aud.play() : aud.pause(); return; }
    var k = ev.key.toUpperCase();
    if (DATA.names[k]) { cues = LSS.setShape(cues, sel, k); build(); draw(); }
  });
  aud.onplay = function () { document.getElementById("play").textContent = "Pause"; };
  aud.onpause = function () { document.getElementById("play").textContent = "Play"; };
  window.addEventListener("beforeunload", function (ev) {
    if (LSS.toTSV(cues, DATA.header) !== saved) { ev.preventDefault(); ev.returnValue = "unsaved"; }
  });
  function follow() {   // while it plays, keep the white line in sight
    var x = aud.currentTime * PX;
    if (!aud.paused && (x < tl.scrollLeft || x > tl.scrollLeft + tl.clientWidth * 0.9)) tl.scrollLeft = x - tl.clientWidth * 0.1;
  }
  (function loop() { draw(); follow(); requestAnimationFrame(loop); })();
  ch.onload = draw; build();
})();
</script></body></html>
"""

assert set(MOUTH_NAMES) == set(MOUTH_SHAPES)
