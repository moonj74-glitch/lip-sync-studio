"""Local synthetic integration: measure each decoded picture against its audio bin."""
import csv, json, math, subprocess, tempfile, wave, sys
from array import array
from fractions import Fraction
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from lipsync import MOUTH_SHAPES, pipeline, batch

RATES = ["23.976","24","25","29.97","30","24000/1001","30000/1001"]
N=60
START=7
HZ=48000
def sound(i):
    return i in (1,4,5,12,13,14,23,31,32,40,41,42,43,50,56,59)

def art(d, rate):
    (d/"mouths").mkdir(parents=True)
    base=Image.new("RGB",(640,360),"#111d2d")
    g=ImageDraw.Draw(base)
    g.rounded_rectangle((24,24,615,335),22,fill="#172c41",outline="#476075",width=2)
    g.text((54,50),"LIP SYNC STUDIO    /    SYNC CHECK",font=ImageFont.load_default(size=17),fill="#8db6c8")
    g.text((54,89),rate+" fps",font=ImageFont.load_default(size=31),fill="#ffffff")
    g.text((54,287),"60 FRAMES     /     1 kHz TONE     /     48 kHz AUDIO",font=ImageFont.load_default(size=16),fill="#c8dce3")
    for x in [63,577]:
        for i in range(9):
            g.line((x-5,166+i*8,x+5,166+i*8),fill="#4a768a",width=2)
    base.save(d/"character.png")
    for k in MOUTH_SHAPES:
        m=Image.new("RGBA",(300,132))
        g=ImageDraw.Draw(m)
        if k=="D":
            g.ellipse((29,5,271,127),fill="#43d8bc")
            g.ellipse((47,19,253,113),fill="white")
        else:
            g.rounded_rectangle((30,60,270,72),6,fill="#ff9860" if k=="A" else "#55718b")
        m.save(d/"mouths"/(k+".png"))

def generate(d,rate):
    fps=Fraction(rate)
    art(d,rate)
    data=dict(start_frame=START,end_frame=START+N,mouth=dict(x=320,y=198),
              head_bob=dict(enabled=False),blink=dict(enabled=False),
              output=dict(fps=rate,height=360,audio=True))
    (d/"shot.json").write_text(json.dumps(data))
    samples=array("h",[0])*round((N+START+5)*HZ/fps)
    poses=[]
    for i in range(N):
        k="D" if sound(i) else "A" if i>0 and sound(i-1) else "X"
        if not poses or poses[-1][1]!=k: poses.append((float(i/fps),k))
        if sound(i):
            a,b=[round((START+j)*HZ/fps) for j in (i,i+1)]
            for j in range(a,b):
                samples[j]=round(11000*math.sin(2*math.pi*1000*j/HZ))
    with wave.open(str(d/"song.wav"),"wb") as w:
        w.setparams((1,2,HZ,0,"NONE",""));w.writeframes(samples.tobytes())
    (d/"cues_override.tsv").write_text("".join(f"{t:.9f} {k}\n" for t,k in poses))
    video=pipeline.make_shot(d,log=lambda m:None)
    assert batch.state(d,None)=="made"
    return video

def measure(video,rate,csvfile):
    fps=Fraction(rate)
    def read(*args):
        return subprocess.check_output(["ffmpeg","-v","error","-i",str(video),*args,"-"])
    raw=read("-map","0:v:0","-vf","crop=8:8:316:194,format=rgb24","-fps_mode","passthrough","-f","rawvideo")
    pcm=array("h",read("-map","0:a:0","-ac","1","-ar","48000","-f","s16le"))
    report=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-show_frames",
           "-select_streams","v:0","-show_entries","frame=pts:stream=time_base,avg_frame_rate","-of","json",str(video)]))
    tb=Fraction(report["streams"][0]["time_base"])
    assert Fraction(report["streams"][0]["avg_frame_rate"])==fps
    pts=[int(x["pts"])*tb for x in report["frames"]]
    assert len(pts)==N and len(raw)==192*N and len(pcm)>=round(N*HZ/fps)-48
    with wave.open(str(video.parents[1]/"work/mix_cut.wav")) as w:
        count=w.getnframes()
        assert count==round((START+N)*HZ/fps)-round(START*HZ/fps)
    rows=[]; errors=[]
    for i,t in enumerate(pts):
        assert t==i/fps
        lo=round(t*HZ); hi=round((i+1)*HZ/fps)
        segment=pcm[lo:hi]
        rms=math.sqrt(sum(x*x for x in segment)/len(segment))
        tile=raw[i*192:(i+1)*192]
        r,g,b=[sum(tile[k::3])/64 for k in range(3)]
        pose="D" if min(r,g,b)>205 else "A" if r>190 else "X"
        target="D" if sound(i) else "A" if i and sound(i-1) else "X"
        ok=pose==target and (rms>2000)==sound(i)
        delta=""
        if sound(i) and not sound(i-1):
            onset=next(j for j in range(max(0,lo-240),hi) if abs(pcm[j])>2500)
            delta=round(1000*(onset/HZ-float(t)),5)
            errors.append(abs(delta))
        rows.append([rate,i,float(t),target,pose,lo,hi,round(rms,2),delta,ok])
    with csvfile.open("x",newline="") as f:
        w=csv.writer(f)
        w.writerow(["fps","frame","video_pts_s","expected","decoded","audio_start","audio_end_exclusive","rms_s16","onset_minus_picture_ms","match"])
        w.writerows(rows)
    result=dict(rate=rate,frames=N,matches=sum(x[-1] for x in rows),onsets=len(errors),
                max_abs_ms=max(errors),cut_samples=count,decoded_pcm_including_padding=len(pcm))
    print(result,flush=True)
    assert result["matches"]==N and result["max_abs_ms"]<1
    return result

if __name__=="__main__":
    root=Path(tempfile.mkdtemp(prefix="meter-")).resolve()
    print(root,flush=True)
    results=[]
    for rate in RATES:
        d=root/("sync_"+rate.replace("/","_"))
        results.append(measure(generate(d,rate),rate,d/"frames.csv"))
    (root/"measurements.json").write_text(json.dumps(results,indent=2))
