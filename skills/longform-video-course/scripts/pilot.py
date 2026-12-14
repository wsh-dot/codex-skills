"""从完整场景单独制作可回听、切换尺寸、记录问题的样片。"""
import argparse
import json
from pathlib import Path
import subprocess
import sys

from course import FPS, read, require, run, sha, stamp, write
from steps import subtitles

HERE = Path(__file__).resolve().parent
MODES = ("silent", "sound", "phone")


def invoke(tool, *args):
    cmd=[sys.executable, "-B", "-X", "utf8", str(HERE/(tool+".py")), *map(str,args)]
    require(subprocess.run(cmd).returncode==0, f"{tool} 未完成。保留已完成的阶段，修复后用新样片目录复测。")


def summary(root):
    plan, clip, check = root/"plan", root/"clip", root/"check"
    timeline=read(plan/"timeline.json")
    report=read(check/"report.json")
    receipt=read(clip/"render.json")
    require(sha(clip/"course.mp4")==receipt["movie_sha256"]==report["movie_sha256"]
            and sha(plan/"timeline.json")==receipt["timeline_sha256"]
            and sha(clip/"course.srt")==sha(plan/"course.srt"),"样片、字幕、时间轴或报告已变化，请重新检验")
    require(not report["errors"] and report["compared_wavs"]==report["hard_caption_cues"]==len(timeline["cues"])
            and report.get("mobile_issues")==[]
            and report.get("sync",{}).get("parts")==report["hard_caption_states"]
            and report.get("checked_board_frames")==report["decoded_video_frames"]==timeline["ticks"]
            and (not report["action_count"] or report["checked_action_frames"]>=report["action_count"]),
            "技术检查缺项或失败，先查看 check/report.json")
    points=[]
    for q in timeline["cues"]:
        actions=q.get("actions") or [dict(tick=0)]
        spans=list(subtitles([q]))
        for i,a in enumerate(actions):
            t=q["start"]+a["tick"]
            p=next(p for p in spans if p["start"]<=t<p["sub_end"])
            points.append(dict(t=t,id=q["id"],scene=q["title"],word=a.get("on") or "句首",
                    caption=p["caption"],stamp=stamp(t).replace(",","."),source=a.get("source","按句"),
                    end=q["start"]+actions[i+1]["tick"] if i+1<len(actions) else q["sub_end"]))
    return dict(version=1,title=timeline["title"],fps=FPS,ticks=timeline["ticks"],movie=report["movie_sha256"],
                timeline=receipt["timeline_sha256"],scenes=timeline["sample_scenes"],status=report["status"],
                warnings=report["audio_warnings"],sync_reviews=report["sync"]["review_parts"],sentences=len(timeline["cues"]),captions=report["hard_caption_states"],
                frames=report["decoded_video_frames"],checked=report["checked_action_frames"],points=points)


def build(args):
    root=args.out.resolve()
    require(not root.exists(),f"输出目录已存在，请换新名称 {root}")
    def opts(names):
        return [s for key in names if getattr(args,key,None) for s in ("--"+key, getattr(args,key))]
    plan, clip, check = root/"plan", root/"clip", root/"check"
    invoke("course","plan",args.manifest,plan,"--scenes",*args.scenes,*opts(["voices","timings"]))
    invoke("render",plan,clip,*opts(["font","ffmpeg","cache"]))
    invoke("verify",clip/"course.mp4",check,"--timeline",plan/"timeline.json",
           "--step-shots","--sync","--clips","*",*opts(["font","ffmpeg"]))
    data=summary(root)
    safe=json.dumps(data, ensure_ascii=False, separators=(",",":")).replace("<","\\u003c").replace(">","\\u003e").replace("&","\\u0026")
    template=(HERE.parent/"assets"/"pilot.html").read_text(encoding="utf8")
    require(template.count("__PILOT_DATA__")==1,"样片验收模板缺失")
    write(root/"pilot.html",template.replace("__PILOT_DATA__",safe))
    print(f'样片 {len(data["scenes"])} 个场景，{len(data["points"])} 个定位点，{data["ticks"]/FPS:.2f} 秒。')
    print(f'请打开 {root / "pilot.html"} 做静音、带声与窄屏检查。再单独播放 clip/course.mp4，窄屏模拟不代表真机验收。')


def validate(data, notes):
    require(isinstance(notes,dict) and notes.get("version")==1 and notes.get("movie")==data["movie"]
            and notes.get("timeline")==data["timeline"],"记录来自其他样片，不能混用")
    rows=notes.get("checks",{})
    require(isinstance(rows,dict) and set(rows)==set(MODES),"缺少静音、带声或窄屏检查记录")
    for mode in MODES:
        row=rows[mode]
        require(isinstance(row,dict) and row.get("verdict") in ("pending","pass","fix")
                and type(row.get("tick")) is int and 0<=row["tick"]<data["ticks"]
                and isinstance(row.get("note"),str),f"{mode} 结论、时间或备注格式不正确")
        require(row["verdict"]=="pending" or row["note"].strip(), f"{mode} 请附判断依据或待修问题")
    return rows


def review(args):
    data=summary(args.root)
    rows=validate(data,read(args.record))
    for key,label in zip(MODES,("静音看图","带声同步","窄屏阅读")):
        row=rows[key]
        state={"pass":"通过","fix":"需修改","pending":"未检查"}[row["verdict"]]
        print(f'{label}　{state}　{stamp(row["tick"])}　{row["note"]}')
    require(all(r["verdict"]=="pass" for r in rows.values()),"样片有待检查或待修项")
    print("三个维度均有通过记录。只适用于该版样片。")
    if data["warnings"]:
        print(f'音轨仍有 {data["warnings"]} 项技术提示，核对 check/decoded.csv 的对应录音。')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="action", required=True)
    make=sub.add_parser("build",help="指定一个或多个难段，生成独立样片与验收页")
    make.add_argument("manifest",type=Path)
    make.add_argument("out",type=Path)
    make.add_argument("--scenes",nargs="+",required=True,help="完整场景 ID，按课稿顺序播放")
    for name in ("voices","timings","font","ffmpeg","cache"):
        make.add_argument("--"+name,type=Path)
    check=sub.add_parser("review",help="核验从验收页导出的记录是否匹配实际视频")
    check.add_argument("root",type=Path)
    check.add_argument("record",type=Path)
    args=parser.parse_args()
    (build if args.action=="build" else review)(args)


if __name__=="__main__":
    run(main)
