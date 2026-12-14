"""本地自检。默认只用标准库。--media 另测 MP4、章节、音频和硬字幕。"""
import argparse
import array
import csv
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
import wave

SKILL = Path(__file__).resolve().parents[2] / "skills" / "longform-video-course"
RATE = 24000


def run(root, script, *args, error=None):
    cmd = [sys.executable, "-B", "-X", "utf8", str(SKILL / "scripts" / script), *map(str, args)]
    p = subprocess.run(cmd, cwd=root, capture_output=True, text=True, encoding="utf-8")
    if error:
        if not p.returncode or error not in p.stderr:
            raise AssertionError((error, p.stdout, p.stderr))
    elif p.returncode:
        raise RuntimeError(p.stderr or p.stdout)


def write_tone(path, n, hz):
    # 仅供计时和对位测试，不能用于判断口播发音。
    sig = array.array("h", (int(3800 * math.sin(2*math.pi*hz*i/RATE) * min(1, i/300, (n-i)/300)) for i in range(n)))
    if sys.byteorder == "big":
        sig.byteswap()
    with wave.open(str(path), "wb") as f:
        f.setparams((1, 2, RATE, 0, "NONE", "NONE"))
        f.writeframes(sig.tobytes())


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def test(root, options):
    doc = read(SKILL / "assets" / "example.json")
    cues = [q for ch in doc["chapters"] for s in ch["scenes"] for q in s["cues"]]
    if len(cues) != 5:
        raise AssertionError("示例句数变化，请同步测试")
    for i, q in enumerate(cues):
        q["wav"] = f"测试音 {i}.wav"
        write_tone(root / q["wav"], RATE*2 + i*701, 340 + i*75)

    def plan(name, *, baseline=False, error=None):
        src = root / (name + ".json")
        src.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        extra = ["--baseline", root / "原版" / "timeline.json"] if baseline else []
        run(root, "course.py", "plan", src, name, *extra, error=error)
        if error:
            if (root/name).exists():
                raise AssertionError("失败后不应留下完整输出目录")
            return
        return read(root / name / "timeline.json")

    first = plan("原版")
    with wave.open(str(root / "原版" / "course.wav"), "rb") as w:
        if w.getnframes() * 24 != first["ticks"] * RATE:
            raise AssertionError("采样累计错误")
    cues[2]["wav"] = "新录音.wav"
    write_tone(root / cues[2]["wav"], RATE*3+402, 730)
    revised = plan("修订", baseline=True)
    if revised["ticks"] - first["ticks"] != 23:
        raise AssertionError("替换一句后应延长 23 格")
    with (root / "修订" / "changes.csv").open(encoding="utf-8-sig", newline="") as f:
        tags = [row["变化"] for row in csv.DictReader(f)]
    if tags != ["沿用", "沿用", "录音", "仅移位", "仅移位"]:
        raise AssertionError(tags)
    extra_fact = dict(doc["evidence"][0], id="unmapped")
    doc["evidence"].append(extra_fact)
    plan("未覆盖", error="未关联")
    doc["evidence"].pop()
    doc["chapters"][-1]["scenes"][-1]["cues"].pop()
    plan("误删", baseline=True, error="旧句缺失")
    print("已验证采样时长、局部替换、后续移位和漏项拦截。")

    if not options.media:
        return
    flags = []
    if options.ffmpeg:
        flags.extend(["--ffmpeg", options.ffmpeg.resolve()])
    if options.font:
        flags.extend(["--font", options.font.resolve()])
    run(root, "render.py", "修订", "成片", *flags)
    run(root, "verify.py", "成片/course.mp4", "检验", "--timeline", "修订/timeline.json", "--clips", "q03", *flags)
    r = read(root / "检验" / "report.json")
    counts = [r[k] for k in ("chapter_count", "compared_wavs", "hard_caption_cues", "exported_clips")]
    if r["errors"] or counts != [2,5,5,1]:
        raise AssertionError(r)
    if (r["mobile_issues"] or r["decoded_grid"]["count"] != revised["ticks"]
            or r["checked_board_frames"] != revised["ticks"] or r["bad_board_frames"]
            or r["mobile"]["video"]["max_span_s"] != 1/24):
        raise AssertionError("普通两章课、静止画面和自测停顿也须逐格输出并检查")
    run(root, "listen.py", "检验")
    if not (root / "检验" / "listen.html").is_file():
        raise AssertionError("没有生成听校页")
    print("已验证两章 MP4、5 句音频与硬字幕，以及片段导出和听校页生成。")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--media", action="store_true")
    cli.add_argument("--ffmpeg", type=Path)
    cli.add_argument("--font", type=Path)
    with tempfile.TemporaryDirectory(prefix="课程自检 # ") as folder:
        test(Path(folder), cli.parse_args())
