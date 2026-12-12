"""从 verify.py 导出的句子生成本地听校页，可选完全离线的第二引擎转写。"""
import argparse
import json
import os
from pathlib import Path
import re

from course import digest, read, require, run, sha, write


def recognize(base, clips, folder):
    require(folder.is_dir() and (folder/"model.bin").is_file(), "需指定本机已就绪的 faster-whisper 模型目录")
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", OMP_NUM_THREADS="3")
    import faster_whisper
    from faster_whisper import WhisperModel
    modelhash = digest([faster_whisper.__version__, [(p.name, sha(p)) for p in sorted(folder.iterdir()) if p.is_file()], "zh", 3])
    cache = base / "asr-cache"
    cache.mkdir(exist_ok=True)
    model = None
    for i,c in enumerate(clips,1):
        audio = base / "clips" / c["file"]
        path = cache / (digest([modelhash,c["sha256"]])+".json")
        if not path.exists():
            if model is None:
                model = WhisperModel(str(folder.resolve()), device="cpu", compute_type="int8", cpu_threads=3,
                                     num_workers=1, local_files_only=True)
            parts,_ = model.transcribe(str(audio), language="zh", task="transcribe", temperature=0.,
                    beam_size=3, condition_on_previous_text=False, vad_filter=False)
            text = "".join(p.text for p in parts).strip()
            write(path, {"output":text})
        c["asr"] = read(path)["output"]
        if i%25 == 0:
            print(f"转写 {i}/{len(clips)}", flush=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("check", type=Path, help="verify.py 生成的含 clips 子目录的检查目录")
    cli.add_argument("--model", type=Path, help="可选，指向已安装的本地 faster-whisper 中文或多语模型目录")
    cli.add_argument("--name", default="listen.html", help="保存在检查目录中的新 HTML 文件名")
    args = cli.parse_args()
    require(re.fullmatch(r"[\w .-]+\.html",args.name,re.I) and not args.name.startswith("."), "请指定单个 HTML 文件名")
    out = args.check / args.name
    require(not out.exists(), f"{out} 已存在，换用 --name")
    data = read(args.check / "clips" / "index.json")
    clips = data["clips"]
    require(clips and data["movie_sha256"] == read(args.check/"report.json")["movie_sha256"], "片段索引与检查版本不符")
    for c in clips:
        require(re.fullmatch(r"\d+\.wav",c["file"]) and sha(args.check / "clips" / c["file"]) == c["sha256"], f'{c["id"]} 片段路径或指纹错误')
    if args.model:
        recognize(args.check, clips, args.model)
    template = (Path(__file__).resolve().parent.parent / "assets" / "listen.html").read_text(encoding="utf-8")
    safe = json.dumps(data,ensure_ascii=False,separators=(",",":")).replace("<","\\u003c").replace(">","\\u003e").replace("&","\\u0026")
    write(out,template.replace("__CLIPS__", safe))
    print(f"已生成 {out}，共 {len(clips)} 句。所有听感结论初始为待听。")


if __name__ == "__main__":
    run(main)
