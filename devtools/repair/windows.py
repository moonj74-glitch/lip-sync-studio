import unittest,json
from unittest.mock import patch
import review as r
from lipsync import pipeline as p,config,cues,preview,singing
from pathlib import Path
def window(name,**kwargs):
    d=r.realistic(r.shot(name,output=dict(height=180),**kwargs))
    (d/'cues_override.tsv').write_text('0 X\n0.125 D\n0.25 A')
    with patch.object(p.audio,'cut_segment',wraps=p.audio.cut_segment) as cut,patch.object(p,'encode',wraps=p.encode) as enc:
        p.make_shot(d,log=r.quiet)
        start,dur=cut.call_args.args[2:]
        return start,dur,len(enc.call_args.args[1])
class Windows(unittest.TestCase):
    def test_control_frame_seam(self):
        a=window('left',start_frame=0,end_frame=13)
        b=window('right',start_frame=13,end_frame=24)
        self.assertEqual((a[2],b[2]),(13,11))
        self.assertEqual(a[0]+a[1],b[0])
        self.assertEqual(a[1]+b[1],1)
    def test_seconds_gap(self):
        a=window('gap_a',start=0,end=.52)
        b=window('gap_b',start=.52,end=1)
        self.assertEqual(a[0]+a[1],b[0])
    def test_seconds_overlap(self):
        a=window('over_a',start=0,end=.522)
        b=window('over_b',start=.522,end=1)
        self.assertEqual(a[0]+a[1],b[0])
    def test_control_approved_heights(self):
        for h in [720,1080]:
            self.assertEqual(r.render.even(h),h)
    def test_control_source_time(self):
        self.assertEqual(config.parse_time('1:23.5','start'),83.5)
    def test_control_no_auto_on_hand(self):
        x=list('XAAXC')
        out,rep=singing.apply(x,24,singing.SingingSettings(closures='auto'),[-10,-10,-42,-10,-10],'bip',True)
        self.assertEqual(x,out)
        self.assertEqual(len(rep.inserted),0)
    def test_control_serialized_replay(self):
        for fps in range(1,121):
            raw=list('XXDAACXDABEFGHX')
            path=r.root/f'{fps}.tsv'
            cues.write_editable(cues.frames_to_cues(raw,fps),path,'fake',7/fps)
            self.assertTrue(cues.check_identity(path.read_text(),'fake',7/fps,fps))
            self.assertEqual(cues.shapes_per_frame(cues.load_cues(path),len(raw),fps),raw)
    def test_control_closure_collision(self):
        self.assertEqual(cues.shapes_per_frame(cues.parse_tsv('0 D\n.25 A\n.251 C'),8,24),list('DDDDDDAC'))
    def test_control_mutation_after_snapshot(self):
        d=r.realistic(r.shot('fresh',end=.5))
        (d/'cues_override.tsv').write_text('0 X')
        p.make_shot(d,log=r.quiet)
        self.assertEqual(r.batch.state(d,None),'made')
        (d/'mouths/D.png').write_text('different')
        self.assertNotEqual(r.batch.state(d,None),'made')
    def test_control_noninteger_fps_rejected(self):
        with self.assertRaises(config.ShotError):config.load_shot(r.shot('decimal',output=dict(fps=23.976)))
if __name__=='__main__':unittest.main(verbosity=2)
