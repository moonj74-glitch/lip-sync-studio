import json, unittest, tempfile, hashlib
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace as NS
from lipsync import cues as c, singing as s, config, pipeline as p, batch, audio, queue as q, previous, render, MOUTH_SHAPES
from tests.test_queue import build_queue,rehash,write_wav,drawn_queue,synthetic_render
from tests.helpers import make_art
def realistic(d):
    make_art(d,(320,180),(20,20))
    write_wav(d/'song.wav',3)
    return d
root=Path(tempfile.mkdtemp()).resolve()
quiet=lambda *a:None
def shot(name,**kw):
    d=root/name
    (d/'mouths').mkdir(parents=True)
    for k in MOUTH_SHAPES:(d/'mouths'/f'{k}.png').write_text(k)
    (d/'character.png').write_text('square')
    (d/'song.wav').write_text('mix marker')
    (d/'shot.json').write_text(json.dumps(dict(mouth=dict(x=3,y=3),**kw)))
    return d
def recorded(name):
    d=shot(name,isolate_vocals='off')
    sh=config.load_shot(d)
    sh.work_dir.mkdir()
    (sh.work_dir/'made_from.json').write_text(json.dumps(p.inputs(sh)))
    sh.output.parent.mkdir()
    sh.output.write_bytes(b'placeholder')
    return d,sh
def fixture(name,end=1):
    return build_queue(root/name,[('S1_L1',1,0,'pib',0,end)])
def change(h,**kw):
    path=h['out']/'S1_L1/shot.json'
    path.write_text(json.dumps({**json.loads(path.read_text()),**kw}))
    rehash(h,'S1_L1/shot.json')
class Review(unittest.TestCase):
    def test_control_cut(self):
        with patch.object(audio.tools,'ffmpeg',return_value='ffmpeg'),patch.object(audio.tools,'run') as run:
            audio.cut_segment(root/'marker',root/'cut',7/24,24/24)
            cmd=run.call_args.args[0]
            self.assertIn('atrim=start_sample=14000:end_sample=62000',cmd[cmd.index('-af')+1])
            self.assertIn('apad=whole_len=48000,atrim=end_sample=48000',cmd[cmd.index('-af')+1])
    def route(self,keep):
        d=shot('route'+str(keep),start_frame=7,end_frame=31,output=dict(audio=keep))
        realistic(d)
        write_wav(d/'vocal.wav',3)
        with patch.object(p.tools,'rhubarb'),patch.object(p.audio,'cut_segment',wraps=audio.cut_segment) as cut,patch.object(p.audio,'to_mono16k',wraps=audio.to_mono16k) as mono,patch.object(p.audio,'run_rhubarb',return_value=[c.Cue(0,'X'),c.Cue(.5,'D')]),patch.object(p,'encode',wraps=p.encode) as enc:
            p.make_shot(d,log=quiet)
            args=enc.call_args.args
            self.assertEqual(args[1],list('X'*12+'D'*12))
            self.assertEqual(args[3],d/'work/mix_cut.wav' if keep else None)
            self.assertEqual(args[4],1)
            self.assertEqual([a.args[2:] for a in cut.call_args_list],[(7/24,1)]*2)
            self.assertEqual(mono.call_args.args[0],d/'work/vocal_cut.wav')
    def test_control_mix(self):self.route(True)
    def test_control_silent(self):self.route(False)
    def test_control_identity(self):
        for song,start in [('b',0),('a',1/24)]:
            with self.assertRaises(c.CueError):c.check_identity(c.identity_header('a',0),song,start,24)
    def test_control_archive(self):
        d,sh=recorded('arch')
        t=previous.set_aside(d)
        self.assertEqual(t,d/'previous/1')
        self.assertTrue((t/'work/made_from.json').exists())
        self.assertEqual((t/'output'/sh.output.name).read_bytes(),b'placeholder')
    def test_control_changed_inputs(self):
        d,sh=recorded('stale')
        (d/'cues_override.tsv').write_text('0 A')
        self.assertIn('changed',batch.state(d,None))
    def test_batch_empty(self):
        d,sh=recorded('empty')
        sh.output.write_bytes(b'')
        self.assertNotEqual(batch.state(d,None),'made')
    def test_batch_isolate(self):
        d,sh=recorded('isolation')
        with patch.object(batch,'make_shot') as make:
            log=[]
            with patch.object(batch,'shot_folders',return_value=[d]):
                rc=batch.run_all(root,isolate='on',log=log.append)
            self.assertNotIn('skipped (up to date)',' '.join(log))
    def test_bad_times(self):
        with self.assertRaises(config.ShotError): config.load_shot(shot('bool',start=True,end=2))
    def test_json_gap(self):
        x=c.parse_json(json.dumps(dict(mouthCues=[dict(start=0,end=.25,value='D'),dict(start=.75,end=1,value='C')])))
        self.assertEqual(c.shapes_per_frame(x,24,24)[12],'X')
    def test_json_backwards(self):
        with self.assertRaises(c.CueError):
            c.parse_json(json.dumps(dict(mouthCues=[dict(start=.1,end=-1,value='D'),dict(start=.5,end=1,value='C')])))
    def test_invisible_override(self):
        d=shot('late',end=1)
        (d/'cues_override.tsv').write_text('0 X\n0.99 D\n1 A')
        with self.assertRaises(c.CueError):p._load_override(config.load_shot(d),'fake',1,quiet)
    def test_last_A(self):
        self.assertIn('A',c.shapes_per_frame(c.parse_tsv('0 D\n0.99 A\n1 X'),24,24))
    def test_control_end(self):
        self.assertEqual(c.shapes_per_frame(c.parse_tsv('0 D\n1 A\n1.01 X'),24,24),['D']*24)
    def test_control_action(self):
        x=list('XXAAADDDAAXX')
        self.assertEqual(sum(a!=b for a,b in zip(x,x[1:])),4)
        self.assertEqual(s.apply(x,24,s.SingingSettings(),None,None,True)[1].final_closures,2)
    def test_report(self):
        _,rep=s.apply(list('XXAAA'),24,s.SingingSettings(),None,None,True)
        self.assertNotIn('Rhubarb gave',' '.join(rep.summary_lines()))
    def test_auto_after_dip(self):
        out,rep=s.apply(list('CCCCCC'),24,s.SingingSettings(closures='auto'),[-10,-10,-25,-42,-10,-10],None,False)
        self.assertEqual([d.frame for d in rep.inserted],[3])
        self.assertEqual(''.join(out),'CCAACC')
    def test_wrong_queue_duration(self):
        h=fixture('skew')
        for role,t in [('song',.951),('vocal',1.049)]:
            name=f'S1_L1/{role}.wav'
            write_wav(h['out']/name,t)
            rehash(h,name)
        rep=q.validate_queue(h['queue_path'])
        self.assertFalse(rep['ok'],rep['entries'])
    def test_queue_frames(self):
        h=fixture('tie',1.020833)
        change(h,end=1.020834)
        rep=q.validate_queue(h['queue_path'])
        sh=config.load_shot(h['out']/'S1_L1')
        if rep['ok']:self.assertEqual(rep['entries'][0]['frames'],round((sh.end-sh.start)*sh.fps))
    def test_queue_zero(self):
        h=fixture('zero',.020834)
        change(h,end=.020833)
        self.assertFalse(q.validate_queue(h['queue_path'])['ok'])
    def test_control_digest(self):
        h=fixture('digest')
        drawn_queue(h)
        out,rc=q.run_queue(h['queue_path'],approve_test=True,render_entry=synthetic_render,runtime_missing_fn=lambda _:[])
        self.assertEqual(rc,0)
        self.assertEqual(out['completed'][0]['output_sha256'],p._sha256(h['out']/out['completed'][0]['output']))
        self.assertEqual(out,json.loads((h['out']/q.RESULT_NAME).read_text()))
    def test_wrong_result(self):
        h=fixture('result')
        out,rc=q.run_queue(h['queue_path'],approve_test=True,render_entry=lambda d,**k:d/'lyrics.txt',runtime_missing_fn=lambda _:[])
        self.assertNotEqual(rc,0)
    def test_control_exact_frame_window(self):
        for fps in range(1,121):
            for first in [0,1,7,2183,86400*fps-1]:
                for n in [1,2,24,184]:
                    self.assertEqual(round(((first+n)/fps-first/fps)*fps),n)
    def test_version_height(self):
        sh=config.load_shot(shot('odd',output=dict(height=721)))
        self.assertEqual(render.even(sh.height),sh.height,sh.output.name)
    def test_control_edited_pose(self):
        text='0 X\n0.500 D\n0.542 A\n0.583 D\n0.958 X'
        self.assertEqual(''.join(c.shapes_per_frame(c.parse_tsv(text),24,24)),'X'*12+'DA'+'D'*9+'X')
    def test_control_no_action(self):
        x=c.shapes_per_frame(c.parse_tsv('0 D\n.25 D\n.5 D\n.75 D'),24,24)
        self.assertEqual(len(s.runs(x)),1)
        self.assertEqual(len(c.frames_to_cues(x,24)),1)
        self.assertEqual(sum(a!=b for a,b in zip(x,x[1:])),0)
    def test_control_queue_changed(self):
        h=fixture('changed')
        rep=q.validate_queue(h['queue_path'])
        ent=rep['_parsed']['entries'][0]
        (ent['dir']/'lyrics.txt').write_text('zop')
        self.assertIn('hash changed',q._reverify_entry(ent,h['out']/q.RESULT_NAME))
    def test_control_queue_guard(self):
        h=fixture('newfile')
        rep=q.validate_queue(h['queue_path'])
        ent=rep['_parsed']['entries'][0]
        (ent['dir']/'cues_override.tsv').write_text('0 A')
        self.assertIn('file set changed',q._reverify_entry(ent,h['out']/q.RESULT_NAME))
    def test_control_queue_failure(self):
        h=build_queue(root/'stop')
        def fail(*args,**kw):raise ValueError('fake')
        rep,rc=q.run_queue(h['queue_path'],approve_test=True,render_entry=fail,runtime_missing_fn=lambda _:[])
        self.assertEqual((rc,len(rep['failed']),len(rep['not_run']),rep['renders']),(1,1,2,1))
    def test_control_source_to_pose(self):
        from PIL import Image
        d=shot('tiles')
        Image.new('RGB',(32,18),'black').save(d/'character.png')
        for i,k in enumerate(MOUTH_SHAPES):
            Image.new('RGBA',(4,4),(10+i,0,0,255)).save(d/'mouths'/f'{k}.png')
        sh=config.load_shot(d)
        mk=render.FrameMaker(sh.character,sh.mouths,8,8,1,'center',18,warn=quiet)
        self.assertEqual([mk.frame(k,j).getpixel((8,8))[0] for j,k in enumerate('XXDDAA')],[18,18,13,13,10,10])
    def test_control_frame_count_gate(self):
        from io import BytesIO
        proc=NS(stdin=BytesIO(),returncode=0,communicate=quiet)
        maker=NS(layout=NS(width=2,height=2),bob_offset=lambda *_:0,frame=lambda *a:NS(tobytes=lambda:bytes(12)))
        with patch.object(render.tools,'ffmpeg',return_value='mock'),patch.object(render.subprocess,'Popen',return_value=proc),patch.object(render.tempfile,'TemporaryFile',return_value=BytesIO()),patch.object(render,'_video_frames',return_value=2),patch.object(render,'_finish') as finish:
            with self.assertRaises(RuntimeError):render.encode(maker,list('XAD'),24,None,3/24,root/'gate.mp4')
            finish.assert_not_called()
    def test_control_cache(self):
        from io import BytesIO
        proc=NS(stdin=BytesIO(),returncode=0,communicate=quiet)
        made=[]
        def frame(k,i,fps,b):
            made.append((k,b))
            return NS(tobytes=lambda:(k.lower() if b else k).encode()*12)
        maker=NS(layout=NS(width=2,height=2),bob_offset=lambda *_:0,frame=frame)
        with patch.object(render.tools,'ffmpeg',return_value='mock'),patch.object(render.subprocess,'Popen',return_value=proc) as pop,patch.object(render.tempfile,'TemporaryFile',return_value=BytesIO()),patch.object(render,'_video_frames',return_value=5),patch.object(render,'_finish'):
            render.encode(maker,list('XXDDD'),24,Path('mix_cut.wav'),5/24,root/'cache.mp4',[False,False,False,True,False])
            self.assertIn('1:a:0',pop.call_args.args[0])
            self.assertEqual(proc.stdin.getvalue()[::12],b'XXDdD')
            self.assertEqual(made,[('X',False),('D',False),('D',True)])
    def test_archived_display(self):
        import base64
        d=realistic(shot('art',end=.5))
        (d/'cues_override.tsv').write_text('0 A')
        p.make_shot(d,log=quiet)
        sh=config.load_shot(d)
        before=p.inputs(sh)
        t=previous.set_aside(d)
        (d/'mouths/A.png').write_text('new shape')
        html=(t/'work/preview.html').read_text()
        data=json.loads(html.split("const DATA = ")[1].split(";\n")[0])
        frozen=base64.b64decode(data['mouths']['A']['frozen'].split(',')[1])
        self.assertEqual(hashlib.sha256(frozen).hexdigest(),before['mouths/A.png'])
    def test_control_dip_alignment(self):
        levels=[-10,-10,-25,-42,-10,-10]
        dips=s.find_dips(levels,s.voiced_frames(levels))
        self.assertEqual([(d.frame,d.length) for d in dips],[(3,2)])
    def test_smooth_lost_reopen(self):
        out,_=s.apply(list('ACDCDCDCCC'),24,s.SingingSettings(),None,None,False)
        self.assertLessEqual(out.count('A'),2)
if __name__=='__main__':unittest.main(verbosity=2)
