"""Adversarial functional tests. All generated material is synthetic."""
import unittest, tempfile, json, wave, shutil, math, hashlib, os
from array import array
from fractions import Fraction
from pathlib import Path
from lipsync import receipt, timing, pipeline, audio, queue, batch, config, cues, render
from tests.test_queue import build_queue, drawn_queue, synthetic_render, rehash, write_wav
from tests.helpers import make_art,write_shot_json

def cutbytes(path):
    with wave.open(str(path)) as w:
        return w.readframes(w.getnframes())

class Stress(unittest.TestCase):
    def setUp(self):
        self.d=Path(tempfile.mkdtemp()).resolve()
    def fixture(self,n=1):
        h=build_queue(self.d/"q",[(f"S{i}_L1",i,0,"bip",i,i+.5) for i in range(1,n+1)])
        drawn_queue(h)
        return h
    def runq(self,h,renderer):
        return queue.run_queue(h['queue_path'],approve_test=True,render_entry=renderer,runtime_missing_fn=lambda _:[])
    def movie(self):
        d=self.d/'drawn'
        make_art(d,(320,180),(24,24))
        write_shot_json(d,end=.5,output=dict(height=180))
        write_wav(d/'song.wav',1)
        (d/'cues_override.tsv').write_text('0 X\n.125 D\n.25 A')
        out=pipeline.make_shot(d,log=lambda *_:None)
        self.assertEqual(batch.state(d,None),"made")
        return d,out
    def test_sample_joins(self):
        for hz in [22050,44100,48000,96000]:
            tone=self.d/f'{hz}.wav'
            with wave.open(str(tone),'wb') as w:
                w.setparams((1,2,hz,0,'NONE',''))
                w.writeframes(array('h',(int(9000*math.sin(2*math.pi*773*i/hz)) for i in range(3*hz))).tobytes())
            for j,rate in enumerate(["23.976","24","25","29.97","30","24000/1001","30000/1001"]):
                fps=float(Fraction(rate))
                def cut(a,b):
                    start,n=timing.window(a,b,fps)
                    dst=self.d/f'{hz}-{j}-{a}-{b}.wav'
                    return cutbytes(audio.cut_segment(tone,dst,start,n/fps))
                with self.subTest(hz=hz,rate=rate):
                    self.assertEqual(cut(0,.522)+cut(.522,1.131)+cut(1.131,2),cut(0,2))
    def test_grid(self):
        for fps in list(range(1,121))+list(timing.RATES.values()):
            for first in range(0,800,13):
                a,n=timing.window(first/fps,(first+1)/fps,fps)
                self.assertEqual(n,1)
                self.assertEqual(timing.samples(a,1/fps,48000)[0],round(first*48000/fps))
                self.assertEqual(cues.shapes_per_frame([cues.Cue(0,'X'),cues.Cue(1/fps,'A')],1,fps),['X'])
                self.assertEqual(cues.shapes_per_frame([cues.Cue(0,'X'),cues.Cue(.9999/fps,'A')],1,fps),['A'])
    def test_old_valid_movie_same_name(self):
        d,out=self.movie()
        old=out.read_bytes()
        pipeline.make_shot(d,redo=True,log=lambda *_:None)
        self.assertNotEqual(old,out.read_bytes())
        out.write_bytes(old)
        self.assertNotEqual(batch.state(d,None),'made')
    def test_changed_override_settings(self):
        d,_=self.movie()
        self.assertNotEqual(batch.state(d,None,'off'),'made')
    def test_corrupt_record(self):
        d,_=self.movie()
        for text in ['null','[]','{}','{"token":null}','{']:
            (d/'work/complete.json').write_text(text)
            self.assertNotEqual(batch.state(d,None),'made')
    def test_wrong_bytes_updated_hash(self):
        d,out=self.movie()
        out.write_bytes(b'not an mp4')
        record=d/'work/complete.json'
        v=json.loads(record.read_text())
        v.update(bytes=out.stat().st_size,sha256=receipt.digest(out))
        record.write_text(json.dumps(v))
        self.assertNotEqual(batch.state(d,None),'made')
    def test_stale_queue_run_and_record(self):
        h=self.fixture()
        folder=h['out']/'S1_L1'
        preserved=self.d/'old'/'S1_L1'
        shutil.copytree(folder,preserved)
        synthetic_render(preserved,log=lambda *_:None)
        def replay(d,**kw):
            for name in ('work','output'):shutil.copytree(preserved/name,d/name)
            return config.load_shot(d).output
        p,rc=self.runq(h,replay)
        self.assertEqual(rc,1)
        self.assertIn('no longer matches',p['failed'][0]['error'])
    def test_changed_earlier_result(self):
        h=self.fixture(2)
        def mutate(d,**kw):
            out=synthetic_render(d,**kw)
            if d.name=='S2_L1': config.load_shot(h['out']/'S1_L1').output.write_bytes(b'changed')
            return out
        p,rc=self.runq(h,mutate)
        self.assertEqual(rc,1)
        self.assertEqual([e['id'] for e in p['failed']],['S1_L1'])
        self.assertEqual([e['id'] for e in p['completed']],['S2_L1'])
    def test_right_name_without_receipt(self):
        h=self.fixture()
        def fake(d,**kw):
            out=config.load_shot(d).output
            out.parent.mkdir()
            out.write_bytes(b"fake mp4")
            return out
        self.assertEqual(self.runq(h,fake)[1],1)
    def test_changed_while_rendering(self):
        h=self.fixture()
        def mutate(d,**kw):
            out=synthetic_render(d,**kw)
            (d/'lyrics.txt').write_text('different')
            return out
        self.assertEqual(self.runq(h,mutate)[1],1)
    def test_truncated_wav(self):
        h=self.fixture()
        key='S1_L1/song.wav'
        file=h['out']/key
        file.write_bytes(file.read_bytes()[:-4])
        rehash(h,key)
        self.assertFalse(queue.validate_queue(h['queue_path'])['ok'])
    def test_one_sample_wrong(self):
        h=self.fixture()
        key='S1_L1/vocal.wav'
        write_wav(h['out']/key,24001/48000)
        rehash(h,key)
        self.assertFalse(queue.validate_queue(h['queue_path'])['ok'])
    def test_json_overlap(self):
        with self.assertRaises(cues.CueError):
            cues.parse_json('{"mouthCues":[{"start":0,"end":1,"value":"D"},{"start":0.25,"end":2,"value":"A"}]}')
    @unittest.skipUnless(os.name=="nt","WINDOWS ONLY: native rename collision")
    def test_windows_no_replace(self):
        a,b=self.d/'part',self.d/'complete'
        a.write_bytes(b'new');b.write_bytes(b'old')
        with self.assertRaises(ValueError):render._finish(a,b)
        self.assertEqual((a.read_bytes(),b.read_bytes()),(b'new',b'old'))
    @unittest.skipUnless(os.name=="nt","WINDOWS ONLY: open file lock")
    def test_windows_locked_file(self):
        a=self.d/'locked'
        a.write_bytes(b'old')
        with a.open('rb'),self.assertRaises(PermissionError):a.rename(self.d/'saved')
if __name__=="__main__":unittest.main(verbosity=2)
