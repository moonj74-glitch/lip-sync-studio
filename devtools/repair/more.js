const vm=require('node:vm'),fs=require('node:fs'),test=require('node:test'),assert=require('node:assert/strict');
const prefix=fs.readFileSync('scratch/ui.js','utf8').split("test('control: first")[0];
const page=new Function('require',prefix+'; return page;')(require);
test('full undo/redo and branching stay distinct from selection',()=>{
  const p=page(), orig=p.el.tsv.value;
  p.time(.25);p.el.add.onclick();p.key('a');const text=p.el.tsv.value;
  p.el.undo.onclick();p.el.undo.onclick();assert.equal(p.el.tsv.value,orig);
  assert.equal(p.el.aud.currentTime,.25);
  p.key('y',true);p.el.redo.onclick();assert.equal(p.el.tsv.value,text);
  p.el.undo.onclick();p.key('c');p.el.redo.onclick();assert.match(p.el.tsv.value,/0.250\s+C/);
});
test('confirmed snapshot cannot mark later unsaved edits clean',async()=>{
  const p=page();p.key('d');await p.save();p.key('c');p.el.confirm.onclick();assert.ok(p.dirty());
  p.el.undo.onclick();p.el.confirm.onclick();assert.ok(!p.dirty());
  p.el.redo.onclick();assert.ok(p.dirty());
});
test('no-op is not an undo entry',()=>{
  const p=page();p.key('d');p.key('d');p.el.early.onclick();p.el.undo.onclick();assert.ok(!p.dirty());
});
test('all exact frame boundaries, half-ties, endpoint and one-frame shots',()=>{
  const l=page().logic;
  for(const rate of [...Array.from({length:120},(_,i)=>i+1),23.976,29.97,24000/1001,30000/1001]){
    const n=Math.round(rate*3),keys=Array.from({length:n},(_,i)=>[+(i/rate).toFixed(4),'XACD'[i%4]]);
    for(let i=0;i<n;i++){
      assert.equal(l.shapeAt(keys,i/rate,rate,n),keys[i][1]);
      assert.equal(l.current((i+.999)/rate,rate,n),i);
      assert.equal(l.addAt(keys,i/rate,rate,n).index,i);
    }
    assert.equal(l.current(n/rate,rate,n),n-1);
    assert.equal(l.current(10,rate,1),0);
    assert.equal(l.nudge(keys,n-1,1,rate,n),keys);
  }
  assert.equal(l.frameOf(.5,1),0);assert.equal(l.frameOf(1.5,1),2);
});
test('seeded edit sequences survive actual Python TSV replay',()=>{
  const p=page(),l=p.logic, rows=[];
  let seed=9174;
  const rnd=n=>{seed=(1664525*seed+1013904223)>>>0;return seed%n};
  for(const fps of [23.976,24,25,29.97,30,24000/1001,30000/1001,120]){
    const n=90;let cues=[[0,'X']];
    for(let i=0;i<2500;i++){
      const sel=rnd(cues.length);
      switch(rnd(5)){
        case 0:cues=l.addAt(cues,rnd(n+5)/fps,fps,n).cues;break;
        case 1:cues=l.setShape(cues,sel,'ABCDX'[rnd(5)]);break;
        case 2:cues=l.remove(cues,sel);break;
        default:cues=l.nudge(cues,sel,rnd(2)?1:-1,fps,n);
      }
      assert.equal(cues[0][0],0);
      assert.ok(cues.at(-1)[0]*fps<n);
      if(i%25===0)rows.push([fps,l.toTSV(cues,''),Array.from({length:n},(_,f)=>l.shapeAt(cues,f/fps,fps,n)).join('')]);
    }
  }
  const py='import sys,json;from lipsync.cues import parse_tsv,shapes_per_frame\nfor fps,text,want in json.load(sys.stdin):\n assert "".join(shapes_per_frame(parse_tsv(text),len(want),fps))==want';
  const result=require('node:child_process').spawnSync(process.env.LSS_PYTHON,['-B','-c',py],{input:JSON.stringify(rows)});
  assert.equal(result.status,0,String(result.stderr));
});
