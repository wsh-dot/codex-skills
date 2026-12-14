"""手机交付回归。默认轻量检查，--media 制造等时长错片，--browser 再运行本地实播。"""
import argparse
from array import array
import csv
import math
from fractions import Fraction
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import wave

from test_workflow import SKILL, RATE, read, run
sys.path.insert(0, str(SKILL/"scripts"))
from course import FPS, sha
from mobile import Grid, front_index
from playback import measure, windows
from render import find_ffmpeg


def unit(root):
    # 时长、首末时间、帧总数和平均帧率完全一样，破坏中间两帧的显示时刻。
    def grid(bad):
        data = Grid(Fraction(1,24000))
        for i in range(120):
            jitter = (250 if i==60 else -250 if i==61 else 0) if bad else 0
            data.add(i*1000+jitter, i%96==0, 1000)
        return data.finish(120000, 120)
    assert not grid(False)["errors"]
    changed = grid(True)
    assert changed["errors"] and changed["off_grid"] == 2 and changed["examples"][0]["index"] == 60
    sparse = Grid(Fraction(1,24))
    sparse.add(0, True, 100)
    sparse.add(100, False, 20)
    res = sparse.finish(120, 120)
    assert res["max_span_s"] == 100/24 and res["max_gop_s"] == 5 and res["errors"]
    path = root/"boxes.mp4"
    data = struct.pack(">I4s",12,b"mdat")+b"moov"
    front = struct.pack(">I4sQ",1,b"moov",16)
    for boxes,ok in [(data+front,False), (front+data,True), (front[:12],False)]:
        path.write_bytes(boxes)
        assert front_index(path) == ok
    segment = dict(error=0, ended=False, end=6, dropped=0, stalls=[],
                   log=[(i/FPS,i/FPS,i) for i in range(144)])
    assert not measure(segment,0,6,1,3,30)["issues"]
    segment["log"][76] = (76/FPS, 5.5, 76)
    assert measure(segment,0,6,1,3,30)["lead_s"] > 2
    segment["log"] = []
    assert measure(segment,0,6,1,3,30)["issues"]
    tests = list(windows(60,[0,20,35],[15]))
    assert {s for a,b,s,t in tests} == {1,1.5,2} and {15,20,35} <= {t for *_,t in tests}
    print("已检查中段错位、长停帧、关键帧、索引、提前显示和无回调。")


def sweep(path, n, hz):
    # 定频音在许多不同延迟处都有近似的相关峰，测试延迟量改用扫频音。
    values = array("h")
    for i in range(n):
        t = i/RATE
        phase = 2*math.pi*(hz*t+110*t*t)
        values.append(int(4800*math.sin(phase)*min(1,i/120,(n-i)/120)))
    if sys.byteorder == "big":
        values.byteswap()
    with wave.open(str(path),"wb") as f:
        f.setparams((1,2,RATE,0,"NONE","NONE"))
        f.writeframes(values.tobytes())


def media(root, options):
    import numpy as np
    from verify import lag_samples
    tone = np.sin(np.arange(2*RATE)*2*math.pi*400/RATE)
    assert lag_samples(np.r_[np.zeros(RATE//8),tone[:-RATE//8]],tone) is None
    ff = find_ffmpeg(options.ffmpeg)
    doc = read(SKILL/"assets/example.json")
    cues = doc["chapters"][0]["scenes"][0]["cues"]
    for i,q in enumerate(cues):
        q["wav"] = f"tone-{i}.wav"
        sweep(root/q["wav"], 2*RATE+i*137, 341+i*75)
    # WAV 的开头与第一个音节相隔 125 ms。第一章无片头，第二句延用上一句至换图。
    doc["chapters"][0]["intro"] = 0
    for q in cues[:2]:
        path = root/q["wav"]
        with wave.open(str(path),"rb") as f:
            tone = f.readframes(f.getnframes())
        with wave.open(str(path),"wb") as f:
            f.setparams((1,2,RATE,0,"NONE","NONE"))
            f.writeframes(bytes(2*(RATE//8))+tone)
        q.update(onset_ms=125, timing_sha256=sha(path))
    cues[1]["pause"] = 126
    cues[1]["beats"] = [{"text":"每份报表节省 6 秒。"}, {"text":"要算耗时降幅，该除以几秒？","on":"要算","ms":1050}]
    for value,issue in [(-2,"非负整数"),(20000,"超出录音时长")]:
        cues[1]["onset_ms"] = value
        (root/"bad.json").write_text(json.dumps(doc,ensure_ascii=False), encoding="utf8")
        run(root,"course.py","plan","bad.json","invalid","--scenes","input",error=issue)
    cues[1]["onset_ms"] = 125
    (root/"demo.json").write_text(json.dumps(doc,ensure_ascii=False), encoding="utf8")
    flags = ["--font", options.font.resolve()] if options.font else []
    run(root,"course.py","plan","demo.json","plan","--scenes","input")
    plan = read(root/"plan/timeline.json")
    first, second, last = plan["cues"]
    assert first["start"]==first["speech"]+2
    assert first["sub_end"]==first["end"]==second["start"]==second["speech"]+2
    assert second["start"]+second["parts"][1]["tick"]==second["speech"]+26
    assert second["end"]-second["sub_end"]==126
    run(root,"render.py","plan","ok","--ffmpeg",ff,*flags)
    run(root,"verify.py","ok/course.mp4","proof","--timeline","plan/timeline.json","--sync","--ffmpeg",ff,*flags)
    profile = read(root/"proof/report.json")
    assert profile["sync"]["max_abs_lag_samples"]==0 and profile["sync"]["parts"]==4
    assert not profile["errors"] and profile["checked_board_frames"]==plan["ticks"]
    with (root/"proof/sync.csv").open(encoding="utf-8-sig",newline="") as f:
        timing = list(csv.DictReader(f))
    assert 40 <= float(timing[0]["字幕领先毫秒"]) <= 50
    assert timing[2]["回听提示"] and not timing[2]["解码候选毫秒"]
    master = root/"ok/course.mp4"
    at = plan["cues"][1]["speech"]/FPS+1.05
    browser = ["--browser",options.browser.resolve()] if options.browser else []
    run(root,"mobile.py",master,"check","--at",at,*browser)
    good = read(root/"check/mobile.json")
    assert good["video"]["count"] == plan["ticks"] and not good["errors"]
    assert good["audio"]["packets"] > 0 and good["device_review"] == "待真机核验"
    if browser:
        assert len(good["browser"]["runs"]) >= 4 and len(good["browser"]["seeks"]) >= 6
    with (root/"check/device.csv").open(encoding="utf-8-sig",newline="") as f:
        steps = list(csv.DictReader(f))
    assert steps and all(q["结论"]=="待核验" and q["成片 SHA-256"]==sha(master) for q in steps)

    def make(name, *args):
        dest = root/name
        dest.mkdir()
        mp4 = dest/"course.mp4"
        subprocess.run([ff,"-v","error","-nostdin","-n","-i",str(master),"-map","0:v:0","-map","0:a:0",
                        "-map_chapters","0",*args,"-movflags","+faststart","-video_track_timescale","24000",
                        str(mp4)],check=True)
        return mp4
    encode = ["-c:v","libx264","-crf","13","-preset","veryfast","-threads","2","-bf","0",
              "-g","90","-pix_fmt","yuv420p","-c:a","copy"]
    held = make("held","-vf",f"select='not(mod(n,12))+eq(n,{plan['ticks']-1})'","-fps_mode","vfr",*encode)
    run(root,"mobile.py",held,"held-report","--same-audio",master,error="发现")
    sparse = read(root/"held-report/mobile.json")
    assert sparse["video_seconds"] == good["video_seconds"] and sparse["same_audio"]
    assert sparse["video"]["max_span_s"] == .5 and sparse["video"]["errors"]
    run(root,"verify.py",held,"held-decode","--ffmpeg",ff,"--mobile",error="发现")
    assert read(root/"held-decode/report.json")["decoded_grid"]["errors"]

    # 一格错误主图藏在题后停顿里，另一格只改硬字幕。两者都不碰时间轴和录音。
    gap = plan["cues"][1]["sub_end"] + 31
    word = plan["cues"][2]["speech"] + 8
    wrong = make("wrong","-vf",f"drawbox=x=300:y=500:w=400:h=90:color=black:t=fill:enable='eq(n,{gap})',"
                 f"drawbox=x=480:y=900:w=900:h=120:color=white:t=fill:enable='eq(n,{word})'",*encode)
    assert not read(root/"ok/render.json")["audio"]["discontinuities"]
    for name in ("course.srt","study.html","render.json"):
        shutil.copyfile(master.parent/name,wrong.parent/name)
    run(root,"verify.py",wrong,"wrong-check","--timeline","plan/timeline.json","--ffmpeg",ff,*flags,error="发现")
    result = read(root/"wrong-check/report.json")
    assert not result["mobile_issues"] and result["checked_board_frames"]==plan["ticks"]
    assert result["bad_board_frames"]==1 and result["bad_caption_frames"]==1, result["errors"]
    assert any(f"第 {gap} 格" in e for e in result["errors"])
    assert any(f"帧 {word}，" in e for e in result["errors"])
    late = make("late","-c:v","copy","-af",f"adelay=125:all=1,atrim=end_sample={plan['ticks']*2000}","-c:a","aac")
    run(root,"mobile.py",late,"late-report","--same-audio",master,error="发现")
    assert read(root/"late-report/mobile.json")["same_audio"] is False
    run(root,"verify.py",late,"late-check","--timeline","plan/timeline.json","--srt","ok/course.srt",
        "--ffmpeg",ff,"--sync",error="发现")
    late_check = read(root/"late-check/report.json")
    assert abs(late_check["sync"]["max_abs_lag_samples"]-RATE//8)<=2, late_check["sync"]
    assert late_check["minimum_correlation"]<.95 and any("相关系数" in e for e in late_check["errors"])
    print("已拦截等时长稀疏帧、单帧主图错误、单帧硬字幕错误及口播延迟，真机检查保留待核验。")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--media",action="store_true")
    cli.add_argument("--ffmpeg",type=Path)
    cli.add_argument("--font",type=Path)
    cli.add_argument("--browser",type=Path)
    args = cli.parse_args()
    with tempfile.TemporaryDirectory(prefix="直开核对 # ") as folder:
        unit(Path(folder))
        if args.media or args.browser:
            media(Path(folder),args)
