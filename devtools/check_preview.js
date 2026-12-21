// Drives work/preview.html in a simulated browser (jsdom) and checks the editing buttons.
// Usage: NODE_PATH=<folder with jsdom installed>/node_modules node devtools/check_preview.js <path to preview.html>
// Prints "preview OK" and exits 0, or prints what failed and exits 1.
const fs = require("fs");
const { JSDOM, VirtualConsole } = require("jsdom");
const vc = new VirtualConsole();
vc.on("jsdomError", (e) => { if (!/navigation/.test(e.message)) console.log("page error: " + e.message); });
const file = process.argv[2];
const html = fs.readFileSync(file, "utf8");
const errors = [];
const dom = new JSDOM(html, {
  runScripts: "dangerously", pretendToBeVisual: true, virtualConsole: vc, url: "file://" + require("path").resolve(file),
  beforeParse(w) {
    w.HTMLCanvasElement.prototype.getContext = () => ({ clearRect() {}, drawImage() {} });
    w.HTMLMediaElement.prototype.play = function () { return Promise.resolve(); };
    w.HTMLMediaElement.prototype.pause = function () {};
    let t = 0;
    Object.defineProperty(w.HTMLMediaElement.prototype, "currentTime", { get() { return t; }, set(v) { t = v; } });
    w.URL.createObjectURL = (b) => { w.__saved = b; return "blob:x"; };
    w.addEventListener("error", (e) => errors.push(e.message));
  },
});
const w = dom.window, d = w.document;
function fail(msg) { console.log("FAIL: " + msg); process.exit(1); }
setTimeout(async () => {
  if (errors.length) fail("script errors: " + errors.join("; "));
  const blocks = d.querySelectorAll(".cue");
  const data = w.eval("DATA");
  if (blocks.length !== data.cues.length) fail(`timeline shows ${blocks.length} blocks, data has ${data.cues.length}`);
  if (d.querySelectorAll(".dip").length !== data.dips.length) fail("dip marks missing");
  // pick the second block and make it closed (A) with the A button
  blocks[1].dispatchEvent(new w.MouseEvent("click", { bubbles: true }));
  const aBtn = [...d.querySelectorAll("#shapes button")].find((b) => b.textContent === "A");
  aBtn.click();
  const lines = () => d.getElementById("tsv").value.trim().split("\n").filter((l) => !l.startsWith("#"));
  let tsv = lines();
  if (!tsv[1].endsWith("\tA")) fail("A button didn't change the picked block: " + tsv[1]);
  // keyboard: D on the same block
  d.dispatchEvent(new w.KeyboardEvent("keydown", { key: "d", bubbles: true }));
  tsv = lines();
  if (!tsv[1].endsWith("\tD")) fail("key D didn't change the block");
  // add a change at 0.5 s past the second cue, then delete it
  const before = tsv.length;
  w.document.getElementById("aud").currentTime = data.cues[1][0] + 0.25;
  d.getElementById("add").click();
  if (lines().length !== before + 1) fail("Add didn't add a change");
  d.getElementById("del").click();
  if (lines().length !== before) fail("Delete didn't remove it");
  // save produces the same text as the box
  d.getElementById("save").click();
  const saved = await new Promise((res) => { const r = new w.FileReader(); r.onload = () => res(r.result); r.readAsText(w.__saved); });
  if (saved !== d.getElementById("tsv").value) fail("saved file differs from the text box");
  if (!saved.startsWith(data.header) || !data.header.includes("# start:")) fail("saved file doesn't say which piece of the song it is for");
  if (!/^0\.000\t[A-HX]\n/.test(saved.slice(data.header.length))) fail("saved file doesn't start at 0");
  console.log(`preview OK (${data.cues.length} changes, ${data.dips.length} dips, save gives ${lines().length} timing lines)`);
  process.exit(0);
}, 300);
