"""回归测试。仅使用合成测试音。加 --media 后渲染并检验实际 MP4。"""
import argparse
from array import array
import copy
from hashlib import sha256
import json
from pathlib import Path
import sys
import tempfile

from test_workflow import SKILL, RATE, read, run, write_tone
sys.path.insert(0, str(SKILL/"scripts"))
from align import after_pause, locate
from steps import subtitles


def save(path, doc):
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf8")


def test(root, options):
    source = SKILL/"assets"/"animated.example.json"
    run(root, "course.py", "check", source)
    doc = read(source)
    cues = [q for ch in doc["chapters"] for sc in ch["scenes"] for q in sc["cues"]]
    for i,q in enumerate(cues):
        q["wav"] = f"测试 {i}.wav"
        write_tone(root/q["wav"], RATE*2+i*701, 320+60*i)
    path = root/"demo.json"
    save(path,doc)
    run(root,"align.py",path,"blank.json")
    data=read(root/"blank.json")
    run(root,"course.py","plan",path,"empty","--timings","blank.json",error="ms 未填写")
    assert not (root/"empty").exists()
    for row in data["cues"].values():
        for i,mark in enumerate(row["marks"],1):
            mark["ms"]=i*260
    data["cues"]["q03"]["marks"][-1]["ms"]=1098
    times=root/"times.json"
    save(times,data)
    run(root,"course.py","plan",path,"plan","--timings",times)
    d=read(root/"plan/timeline.json")
    q3=d["cues"][2]
    assert q3["initial"]["values"]==[8,2] and q3["initial"]["gap"]
    assert q3["start"]+q3["actions"][-1]["tick"] == q3["speech"]+27
    subs=list(subtitles([q3]))
    assert all("75%" not in s["caption"] for s in subs[:-1])
    assert "75%" in subs[-1]["caption"] and subs[-1]["start"]==q3["speech"]+27
    assert subs[-2]["layout"]==subs[-1]["caption"]
    assert all(a["sub_end"]==b["start"] for a,b in zip(subs,subs[1:]))
    assert len(list(subtitles(d["cues"])))>len(cues)
    assert (root/"plan/steps.csv").is_file()

    # 脚本范围、时间、录音三个方向分别破坏一个约束。
    for ms,word in [(259,"时间倒序"), (261,"时间倒序"), (8000,"超出原始"), (False,"ms 未填写")]:
        altered=copy.deepcopy(data)
        altered["cues"]["q01"]["marks"][1]["ms"]=ms
        save(root/"invalid.json",altered)
        run(root,"course.py","plan",path,"bad","--timings","invalid.json",error=word)
    q=cues[2]
    q["beats"][-1]["text"]=" 15%。"
    save(root/"badcap.json",doc)
    run(root,"course.py","check","badcap.json",error="拼接")
    q["beats"][-1]["text"]=" 75%。"
    wave=root/q["wav"]
    original=wave.read_bytes()
    write_tone(wave,RATE*2+2*701,855)
    run(root,"course.py","plan",path,"stale","--timings",times,error="重新定位")
    run(root,"align.py",path,"fresh.json","--previous",times)
    fresh=read(root/"fresh.json")["cues"]
    assert fresh["q01"]==data["cues"]["q01"] and fresh["q03"]["marks"][0]["ms"] is None
    wave.write_bytes(original)
    words=[dict(text=t,start_ms=100*i,score=.9) for i,t in enumerate(["现在","75","%","再","75%"])]
    assert locate({"on":"百分之七十五","asr":"75%"},words)[0] is None
    assert locate({"on":"百分之七十五","asr":"75%","take":2},words)[0]==400
    assert locate({"on":"现在","asr":"現在"},words)[0]==0
    assert locate({"on":"在"},words)[0] is None
    decimals=[dict(text=t,start_ms=100*i,score=.9) for i,t in enumerate(["数值","3",".","5","和","80","%"])]
    assert locate({"on":"35"},decimals)[0] is None
    assert locate({"on":"5"},decimals)[0] is None
    assert locate({"on":"8"},decimals)[0] is None
    assert locate({"on":"3.5"},decimals)[0]==100
    assert locate({"on":"80%"},decimals)[0]==500
    assert after_pause(0,440,array("h",[0]*4800+[1000]*4800))==190

    # 录音自带间隔时不加前后空白。未选中场景不依赖其录音。
    primary=doc["chapters"][0]
    primary["intro"]=0
    sc=primary["scenes"][0]
    sc["pacing"]="recorded"
    for item in sc["cues"]:
        item["timing_sha256"]=sha256((root/item["wav"]).read_bytes()).hexdigest()
        for b,m in zip(item["beats"][1:],data["cues"][item["id"]]["marks"]):
            b["ms"]=m["ms"]
    cues[-1]["wav"]="尚未配音.wav"
    doc["minutes"]=[90,120]
    save(root/"sample.json",doc)
    run(root,"course.py","plan","sample.json","cut","--scenes","input")
    small=read(root/"cut/timeline.json")
    assert len(small["cues"])==3 and small["cues"][0]["speech"]==0 and small["cues"][-1]["sub_end"]==small["ticks"]
    assert [q["id"] for q in small["cues"]]==["q01","q02","q03"]
    print("已验证计时、分段、拼回原文、同格冲突、录音过期、搜索歧义、静音修正和片段范围。")

    if not options.media:
        return
    flags=[]
    for key in ("font","ffmpeg"):
        if getattr(options,key):
            flags.extend(["--"+key,getattr(options,key).resolve()])
    run(root,"render.py","plan","first","--cache","cache",*flags)
    run(root,"verify.py","first/course.mp4","proof","--timeline","plan/timeline.json","--step-shots",*flags)
    report=read(root/"proof/report.json")
    assert report["hard_caption_states"]==len(list(subtitles(d["cues"])))
    assert report["decoded_video_frames"]==report["checked_board_frames"]==d["ticks"]
    assert not report["mobile_issues"] and not report["decoded_grid"]["off_grid"]
    assert report["checked_action_frames"]>=report["action_count"]>0
    assert report["compared_wavs"]==5 and report["hard_caption_cues"]==5 and not report["errors"]
    # 真正解码相邻两帧，观察 6 ÷ 8 的左缘。不能因补出 75% 而重排。
    import av
    import numpy as np
    reveal=q3["start"]+q3["actions"][-1]["tick"]
    edges=[]
    with av.open(str(root/"first/course.mp4")) as movie:
        for index,frame in enumerate(movie.decode(video=0)):
            if index in (reveal-1,reveal):
                strip=frame.to_ndarray(format="rgb24")[722:840,900:1810]
                ink=np.where(strip[:,:,0]<100)[1]
                edges.append((int(ink.min()),int(ink.max())))
            if index>=reveal:
                break
    assert abs(edges[1][0]-edges[0][0])<=2 and edges[1][1]-edges[0][1]>50,edges
    r=read(path)
    r["chapters"][0]["scenes"][0]["cues"][2]["beats"][-1]["show"]["hint"]="对照改动前的耗时"
    save(root/"edited.json",r)
    run(root,"course.py","plan","edited.json","secondPlan","--timings",times,"--baseline","plan/timeline.json")
    newer=read(root/"secondPlan/timeline.json")
    assert newer["master_sha256"]==d["master_sha256"] and newer["cues"][2]["change"]=="画面"
    assert newer["cues"][4]["change"]=="沿用"
    run(root,"render.py","secondPlan","second","--cache","cache",*flags)
    assert len(list((root/"cache").glob("*.mp4")))==3
    assert (root/"first/course.mp4").read_bytes()!=(root/"second/course.mp4").read_bytes()
    run(root,"pilot.py","build","sample.json","sample","--scenes","input",*flags)
    assert 'href="clip/course.mp4"' in (root/"sample/pilot.html").read_text(encoding="utf8")
    receipt=read(root/"sample/clip/render.json")
    notes=dict(version=1,movie=receipt["movie_sha256"],timeline=receipt["timeline_sha256"],
               checks={k:dict(verdict="pending",tick=0,note="") for k in ("silent","sound","phone")})
    save(root/"record.json",notes)
    run(root,"pilot.py","review","sample","record.json",error="待检查")
    notes["movie"]="wrong"
    save(root/"wrong.json",notes)
    run(root,"pilot.py","review","sample","wrong.json",error="其他样片")
    print("已验证动作与字幕实帧、局部缓存失效、独立样片与错版记录拦截。")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--media",action="store_true")
    cli.add_argument("--ffmpeg",type=Path)
    cli.add_argument("--font",type=Path)
    with tempfile.TemporaryDirectory(prefix="分步验收 # ") as folder:
        test(Path(folder),cli.parse_args())
