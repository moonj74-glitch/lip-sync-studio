const vm=require('node:vm'),fs=require('node:fs'),test=require('node:test'),assert=require('node:assert/strict');
const script=fs.readFileSync('candidate/lipsync/preview.py','utf8').split('<script>')[1].split('</script>')[0];
function page(cues=[[0,'X'],[.5,'D']],fps=24) {
  let el={},events={},blob,clicks=0;
  function element(){return {children:[],style:{},currentTime:0,paused:true,
    appendChild(e){this.children.push(e)},querySelectorAll(){return []},
    click(){clicks++},remove(){},getContext(){return {clearRect(){},drawImage(){}}}}}
  const addEventListener=(name,f)=>events[name]=f;
  const document={body:element(),createElement:element,addEventListener,getElementById(k){return el[k]??=element()}};
  const names={X:'rest',A:'closed',C:'open',D:'wide'};
  const data={cues,fps,header:'# start: 0\n',duration:1,character:{w:100,h:100,src:'dot'},mouths:Object.fromEntries(Object.keys(names).map(k=>[k,{w:1,h:1,src:k}])),mouth:{x:1,y:1,scale:1},names,start_frame_in_song:0,expected_closures:null,dips:[]};
  data.dips=[{frame:12,added:true,depth:19}];
  const ctx={document,window:{addEventListener},Image:class{},location:{pathname:'/work/preview.html'},Blob,URL:{createObjectURL(b){blob=b;return 'mock'}},requestAnimationFrame(f){events.tick=f}};
  vm.runInNewContext(script.replace('/*DATA*/null',JSON.stringify(data)),ctx);
  return {el,events,logic:ctx.LSS,time(t){el.aud.currentTime=t;events.tick()},key(key,ctrlKey=false){events.keydown({key,ctrlKey,target:{tagName:'BODY'}})},dirty(){let flag=false;events.beforeunload({preventDefault(){flag=true}});return flag},save(){el.save.onclick();assert.equal(clicks,1);return blob.text()}};
}
test('control: first cue cannot move or disappear',()=>{let {el}=page(),x=el.tsv.value;el.del.onclick();el.late.onclick();assert.equal(el.tsv.value,x)});
test('control: neighbor collision is rejected',()=>{let {logic:l}=page(),c=[[0,'X'],[.5,'D'],[13/24,'A']];assert.equal(l.nudge(c,1,1,24),c)});
test('control: save bytes match displayed text',async()=>{let p=page();p.key('a');assert.equal(await p.save(),p.el.tsv.value)});
test('control: changing then restoring pose clears dirty flag',()=>{let p=page();p.key('a');assert.ok(p.dirty());p.key('x');assert.ok(!p.dirty())});
test('frame label and displayed shape agree at .49',()=>{let p=page();p.time(.49);assert.match(p.el.frame.textContent,/frame 11,.*mouth X/)});
test('frame one at 24 fps displays the new pose',()=>{let p=page([[0,'X'],[.0417,'D']]);p.time(1/24);assert.match(p.el.frame.textContent,/frame 1,.*mouth D/)});
test('last visible interval cannot create frame 24',()=>{let p=page();p.time(.99);p.el.add.onclick();p.key('a');assert.match(p.el.tsv.value,/0\.958\s+A/)});
test('last change stays inside 24 frames',()=>{let p=page([[0,'X'],[.9583,'C']]);p.time(23/24);p.el.add.onclick();let old=p.el.tsv.value;p.el.late.onclick();assert.equal(p.el.tsv.value,old)});
test('split A hold is one A run',()=>{let p=page([[0,'X'],[.5,'A']]);p.time(.75);p.el.add.onclick();assert.equal(p.el.closures.textContent,'Closed-lip changes: 1')});
test('initial A hold is not a closing transition',()=>{let p=page([[0,'A']]);assert.equal(p.el.closures.textContent,'Closed-lip changes: 0')});
test('no completed download: keep dirty state',async()=>{let p=page();p.key('a');await p.save();assert.ok(p.dirty())});
test('feature probe: Ctrl+Z restores prior text',()=>{let p=page(),old=p.el.tsv.value;p.key('a');p.key('z',true);assert.equal(p.el.tsv.value,old)});
test('control: add picks frame already occupied at all rates',()=>{let l=page().logic;for(let f=1;f<=120;f++)for(let i=0;i<f;i++){let c=[[+(i/f).toFixed(4),'D']];assert.equal(l.addAt(c,i/f,f).cues,c)}});
test('reopened dip is not still marked closed',()=>{let p=page([[0,'X'],[.5,'A']]);p.time(.5);p.el.add.onclick();p.key('d');assert.equal(p.el.lane.children.at(-1).className,'dip')});
test('control: keyboard edit targets picked block',()=>{let p=page();p.el.lane.children[1].onclick({stopPropagation(){}});p.time(.1);p.key('a');assert.ok(p.el.tsv.value.endsWith('0.000\tX\n0.500\tA\n'))});
test('control: insert then delete restores timing',()=>{let p=page(),old=p.el.tsv.value;p.time(.3);p.el.add.onclick();p.el.del.onclick();assert.equal(p.el.tsv.value,old);assert.ok(!p.dirty())});
