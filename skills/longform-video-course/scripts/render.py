"""把已核实的时间轴渲染成带硬字幕、章节、连续 AAC 的 MP4 和离线学习页。"""
import argparse
from collections import defaultdict
from fractions import Fraction
from functools import lru_cache
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

import board
from steps import subtitles
from course import (FPS, digest, metadata, output, read, require, run, sha, srt, write)

W, H, FOOT = 1920, 1080, 872
PAPER, INK, TEAL, GREY, AMBER = "#F6F4EB", "#112F34", "#006F63", "#4D6869", "#D47936"
TB = Fraction(1, FPS)
STUDY = Path(__file__).resolve().parent.parent / "assets" / "study.html"


def find_ffmpeg(arg):
    name = arg or os.environ.get("FFMPEG_EXE") or shutil.which("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
    if not name:
        try:
            import imageio_ffmpeg
            name = imageio_ffmpeg.get_ffmpeg_exe()
        except ImportError:
            pass
    require(name, "请用 --ffmpeg 指向本地 FFmpeg 可执行文件")
    exe = Path(name).resolve()
    require(exe.is_file() and (os.name != "nt" or exe.suffix.lower() == ".exe"), f"请指定可执行文件，避免批处理封装 {exe}")
    return str(exe)


def find_font(path):
    choices = [path] if path else [Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/msyh.ttc",
                Path("/System/Library/Fonts/PingFang.ttc"), Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc")]
    for p in choices:
        if Path(p).is_file():
            return Path(p).resolve()
    raise ValueError("请用 --font 指定中文 TrueType / OpenType 字体文件")


class Design:
    def __init__(self, font):
        from fontTools.ttLib import TTFont
        self.path = str(font)
        with TTFont(self.path, fontNumber=0) as f:
            self.glyphs = set(f.getBestCmap())

    @lru_cache(maxsize=100)
    def font(self, size):
        from PIL import ImageFont
        return ImageFont.truetype(self.path, size)

    def fit(self, text, width, size, minimum):
        missing = set(ch for ch in text if not ch.isspace() and ord(ch) not in self.glyphs)
        require(not missing, f"字体缺字 {sorted(missing)}，内容为 {text}")
        for pt in range(size, minimum - 1, -2):
            f = self.font(pt)
            if f.getlength(text) <= width:
                return f
        raise ValueError(f"排版超宽，请分句或改用图帧 · {text}")

    def label(self, pen, xy, text, width, size, minimum, color=INK, anchor="lm", stroke=0):
        font = self.fit(text, width, size, minimum)
        pen.text(xy, text, font=font, anchor=anchor, fill=color, stroke_width=stroke, stroke_fill=color)

    @lru_cache(maxsize=4)
    def caption(self, text, layout=""):
        from PIL import Image, ImageDraw
        box = Image.new("RGB", (W, H - FOOT), INK)
        if text:
            pen = ImageDraw.Draw(box)
            visible = text
            if layout:
                require(layout.startswith(text),"逐步字幕前缀与后续文字不符")
                text = layout
            if self.font(53).getlength(text) <= 1700:
                rows = [text]
            else:
                good = [i for i in range(1, len(text)) if text[i] not in "，。？！；：、）】”.,!?"
                        and text[i-1] not in "（【“" and not (text[i-1].isascii() and text[i].isascii()
                        and not text[i-1].isspace() and not text[i].isspace())]
                require(good, f"字幕无法合理折行 {text}")
                def score(i):
                    left, right = self.font(52).getlength(text[:i]), self.font(52).getlength(text[i:])
                    return max(left, right) - (175 if text[i-1] in "，。？！；、" else 0)
                cut = min(good, key=score)
                rows = [text[:cut], text[cut:]]
            pt = min(self.fit(t, 1700, 53, 43).size for t in rows)
            for i, row in enumerate(rows):
                y = 102 + (2*i+1-len(rows))*36
                if not layout:
                    self.label(pen, (960, y), row, 1700, pt, pt, "white", "mm")
                else:
                    part, visible = visible[:len(row)], visible[len(row):]
                    if part:
                        self.label(pen,(960-self.font(pt).getlength(row)/2,y),part,1700,pt,pt,"white","lm")
        return box

    def opening(self, plan, ch, index, f):
        from PIL import Image, ImageDraw
        im = Image.new("RGB", (W, H), INK)
        p = ImageDraw.Draw(im)
        self.label(p, (132, 155), plan["title"], 1570, 44, 32, "#C4E5D7")
        p.line((132, 236, 1788, 236), fill="#436467", width=2)
        self.label(p, (132, 402), f"第 {index:02} 章", 720, 56, 54, "#F7B076")
        self.label(p, (132, 560), ch["title"].split("  ", 1)[1], 1650, 106, 58, PAPER, "lm", 1)
        n = len(plan["chapters"])
        length = 1656 / n
        for j in range(n):
            x = 132 + j * length
            width = max(1, length - min(15, length * .18))
            p.rectangle((x, 852, x + width, 865), "#416566")
            if j < index:
                p.rectangle((x, 852, x + width * (f if j+1 == index else 1), 865), "#F7B076" if j+1 == index else "#88CCBB")
        return im

    def board(self, root, ch, q, tick):
        from PIL import Image, ImageDraw, ImageOps
        im = Image.new("RGB", (W, H), PAPER)
        p = ImageDraw.Draw(im)
        p.rectangle((0, 0, 22, FOOT), TEAL)
        self.label(p, (122, 75), ch["title"], 1240, 39, 29, TEAL, "lm", 1)
        if q["tag"]:
            self.label(p, (1798, 75), q["tag"], 400, 35, 27, GREY, "rm")
        p.line((122, 134, 1798, 134), "#B3C5BD", 2)
        self.label(p, (122, 222), q["title"], 1676, 71, 45, INK, "lm", 1)
        if q.get("stage"):
            board.draw(self,p,q,tick)
        elif q.get("frames"):
            active = next(a for a in reversed(q["frames"]) if a["tick"] <= tick)
            with Image.open(root / active["image"]) as raw:
                art = ImageOps.exif_transpose(raw).convert("RGBA")
                art = ImageOps.contain(art, (1676, 532), Image.Resampling.LANCZOS)
                im.paste(art, ((W - art.width)//2, 566 - art.height//2), art.getchannel("A"))
        elif q.get("bars"):
            self.label(p, (122, 356), q["heading"], 1676, 58, 40, TEAL, "lm", 1)
            bars = q["bars"]
            for j, (name, v) in enumerate(bars["rows"]):
                y = 566 + (2*j+1-len(bars["rows"]))*58
                self.label(p, (122, y), name, 290, 43, 29)
                p.rectangle((438, y-23, 1480, y+23), fill="#E0E6DF")
                x = 438 + round(1042*v/bars["max"] * ease(tick / 18))
                if x > 438:
                    p.rectangle((438, y-23, x, y+23), fill=(TEAL, AMBER, INK)[j])
                self.label(p, (1796, y), f"{v} {bars['unit']}", 284, 48, 28, INK, "rm", 1)
        else:
            p.rectangle((122, 356, 216, 369), AMBER)
            self.label(p, (122, 520), q["heading"], 1676, 104, 52, TEAL, "lm", 1)
        if q.get("detail"):
            self.label(p, (122, 782 if q.get("bars") else 698), q["detail"], 1676, 49, 35, GREY)
        return im


def ease(x):
    return 1 - (1 - min(1, max(0, x)))**3


def chapter_frames(design, plan, ch, index, cues, root):
    intro = ch["body"] - ch["start"]
    if intro:
        points = list(range(0, min(19, intro), 2))
        for k in points:
            yield k, design.opening(plan, ch, index, ease(k / max(1, points[-1])) if len(points)>1 else 1), k == 0
    for q in cues:
        start = q["start"] - ch["start"]
        sub = q["sub_end"] - q["start"]
        span = q["end"] - q["start"]
        parts = list(subtitles([q]))
        keys = {0} | {a["tick"] for a in q.get("frames", [])} | board.ticks(q)
        keys.update(p["start"]-q["start"] for p in parts)
        if q.get("bars"):
            keys.update(range(0, min(19, sub), 2))
            keys.add(min(18, sub-1))
        if sub < span:
            keys.add(sub)
        for k in sorted(keys):
            if k < sub:
                im = design.board(root, ch, q, k)
            else:
                im = im.copy()
            part = next(p for p in reversed(parts) if p["start"] <= k+q["start"])
            cap = design.caption(part["caption"], part["layout"]) if k < sub else design.caption("")
            im.paste(cap, (0, FOOT))
            yield start + k, im, k == 0

def encode(path, frames, total, continuous=False):
    import av
    pending = {}
    with av.open(str(path), "w", options={"video_track_timescale": "24000"}) as sink:
        st = sink.add_stream("libx264", rate=FPS)
        st.width, st.height, st.pix_fmt = W, H, "yuv420p"
        st.time_base = st.codec_context.time_base = TB
        st.options = {"preset":"veryfast", "crf":"16", "threads":"2", "tune":"stillimage",
                      "g":"90", "bf":"0", "sc_threshold":"0", "rc-lookahead":"4", "keyint_min":"1"}

        def push(packet):
            packet.duration = pending.pop(packet.pts)
            sink.mux(packet)

        def send(item, end):
            k, im, key = item
            require(0 <= k < end <= total, f"图帧时间不连续 {k} 到 {end}")
            frame = av.VideoFrame.from_image(im).reformat(format="yuv420p")
            # 大间隔变帧率素材在部分浏览器会跨过短动作。分步章节保持恒定帧距。
            # 停留段只绘制、转色一次，复用同一帧的像素，不缓存整章图像。
            for t in (range(k,end) if continuous else [k]):
                frame.pts, frame.time_base = t, TB
                pending[t] = 1 if continuous else end-k
                frame.pict_type = av.video.frame.PictureType.I if key and t==k else av.video.frame.PictureType.NONE
                for packet in st.encode(frame):
                    push(packet)

        prev = next(frames)
        require(prev[0] == 0, "章首缺帧")
        for item in frames:
            send(prev, item[0])
            prev = item
        if prev[0] < total-1:
            send(prev, total-1)
            prev = (total-1, prev[1], False)
        send(prev, total)
        for packet in st.encode(None):
            push(packet)
        require(not pending, "视频编码后还有未写出的帧")
    with av.open(str(path)) as f:
        st = f.streams.video[0]
        require(st.duration * st.time_base == total * TB, "章节时长错误")
        prev = 0
        for p in f.demux(st):
            if p.size:
                require(prev == p.pts and p.duration > 0, "章内帧时间戳不连续")
                prev = p.pts + p.duration
        require(prev * st.time_base == total * TB, "末帧时长丢失")


def study(plan, include_pdf=False):
    data = dict(pdf=include_pdf, title=plan["title"], fps=FPS, chapters=plan["chapters"],
                evidence=[{k:e[k] for k in ("id", "mode", "label", "point", "pages", "limit") if k in e}
                          for e in plan["evidence"] if e["mode"] != "omit"],
                cues=[{k:q[k] for k in ("id","chapter","title","start","stop","sub_end","end","caption","refs","quiz","old_start","parts") if k in q}
                      for q in plan["cues"]])
    for item,q in zip(data["cues"],plan["cues"]):
        if q.get("actions"):
            item["lastAction"] = q["actions"][-1]["tick"]
        if item.get("parts"):
            item["parts"] = [dict(tick=p["tick"],text=p["text"]) for p in item["parts"]]
    safe = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    template = STUDY.read_text(encoding="utf-8")
    require(template.count("__COURSE_DATA__") == 1, "离线学习页模板缺失")
    return template.replace("__COURSE_DATA__", safe)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("plan", type=Path, help="course.py plan 的输出目录")
    cli.add_argument("out", type=Path, help="新的成片目录")
    cli.add_argument("--font", type=Path)
    cli.add_argument("--ffmpeg", type=Path)
    cli.add_argument("--cache", type=Path, help="供多版共用的本地章节缓存")
    cli.add_argument("--include-pdf", action="store_true", help="在允许附带原文时，复制经核对的 source.pdf 并生成物理页链接")
    args = cli.parse_args()
    import av
    import PIL
    exe, font = find_ffmpeg(args.ffmpeg), find_font(args.font)
    design = Design(font)
    root = args.plan.resolve()
    plan = read(root / "timeline.json")
    require(plan["fps"] == FPS and plan["version"] == 1, "时间轴版本不兼容")
    manifest = root / plan["manifest"]
    require(sha(manifest) == plan["manifest_sha256"], "脚本已修改，请重跑 plan")
    if plan.get("timings"):
        require(sha(root / plan["timings"]) == plan["timings_sha256"], "关键词时间已修改，请重跑 plan")
    original = None
    if args.include_pdf:
        info = read(manifest).get("source")
        require(info and plan.get("source_sha256"), "尚未绑定原文，不能附带 PDF")
        original = (manifest.parent / info["file"]).resolve()
        require(sha(original) == plan["source_sha256"], "原文版本变化，请重新建档")
    require(sha(root / "course.wav") == plan["master_sha256"], "音频已修改，请重跑 plan")
    require((root / "course.srt").read_text(encoding="utf-8-sig") == srt(plan["cues"]), "字幕已修改，请重跑 plan")
    require((root / "chapters.ffmeta").read_text(encoding="utf-8") == metadata(plan), "章节表已修改，请重跑 plan")
    by_ch = defaultdict(list)
    for q in plan["cues"]:
        by_ch[q["chapter"]].append(q)
        if q.get("actions"):
            require(sha(root / q["wav"])==q["sha256"], f'{q["id"]} 关键词绑定的音频已更换，请重新定位')
        for a in q.get("frames", []):
            require(sha(root / a["image"]) == a["sha256"], f'{q["id"]} 图帧已变化，请重跑 plan')
    cache = (args.cache or root / "render-cache").resolve()
    cache.mkdir(parents=True, exist_ok=True)
    font_sha = sha(font)
    generation = [sha(__file__), sha(board.__file__), sha(Path(__file__).with_name("steps.py")), av.__version__, PIL.__version__, font_sha, FPS, plan["title"], len(plan["chapters"])]
    concat = ["ffconcat version 1.0"]
    with output(args.out) as out, tempfile.TemporaryDirectory(dir=cache) as work:
        tmp = Path(work)
        for i, ch in enumerate(plan["chapters"], 1):
            cues = by_ch[ch["id"]]
            total = ch["end"] - ch["start"]
            track = [[q["start"]-ch["start"], q["sub_end"]-q["start"], q["end"]-q["start"], q["caption"], q["visual"]] for q in cues]
            continuous = any(q.get("stage") or q.get("actions") for q in cues)
            key = digest([generation, i, ch["title"], total, ch["body"]-ch["start"], continuous, track])
            path, meta = cache / (key + ".mp4"), cache / (key + ".json")
            cached = path.is_file() and meta.is_file() and read(meta).get("sha256") == sha(path)
            if not cached:
                part = tmp / "writing.mp4"
                frames = chapter_frames(design, plan, ch, i, cues, root)
                encode(part, frames, total, continuous)
                write(tmp / "writing.json", dict(sha256=sha(part)))
                os.replace(part, path)
                os.replace(tmp / "writing.json", meta)
            concat.extend([f"file '{path.name}'", f"duration {total/FPS:.9f}"])
            print("复用" if cached else "渲染", ch["title"], flush=True)
        # 拼接表仅使用脚本自己产出的十六进制文件名。
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=cache, suffix=".ffconcat", delete=False) as f:
            f.write("\n".join(concat) + "\n")
        try:
            cmd = [exe, "-hide_banner", "-loglevel", "error", "-nostdin", "-n", "-f", "concat", "-safe", "1",
                   "-i", Path(f.name).name, "-i", str(root / "course.wav"), "-f", "ffmetadata", "-i", str(root / "chapters.ffmeta"),
                   "-map", "0:v:0", "-map", "1:a:0", "-map_chapters", "2", "-map_metadata", "2", "-c:v", "copy",
                   "-c:a", "aac", "-ar", "48000", "-b:a", "128k", "-movflags", "+faststart", "-video_track_timescale", "24000",
                   str(out / "course.mp4")]
            # concat 按 URL 规则处理清单路径，绝对路径里的 # 会截断其后部分。
            # 在缓存目录内用纯文件名打开清单，其他输入与输出仍用绝对路径。
            require(subprocess.run(cmd, cwd=cache).returncode == 0, "音画封装失败")
        finally:
            Path(f.name).unlink(missing_ok=True)
        with av.open(str(out / "course.mp4")) as movie:
            for st in (movie.streams.video[0], movie.streams.audio[0]):
                require(abs(float(st.duration * st.time_base) - plan["ticks"]/FPS) <= .04, "成片时长与时间轴不吻合")
        shutil.copyfile(root / "course.srt", out / "course.srt")
        if original:
            shutil.copyfile(original, out / "source.pdf")
            require(sha(out / "source.pdf") == plan["source_sha256"], "学习页原文副本指纹异常")
        write(out / "study.html", study(plan, bool(original)))
        write(out / "render.json", {"font_sha256":font_sha, "timeline_sha256":sha(root / "timeline.json"),
                                    "movie_sha256":sha(out / "course.mp4"), "renderer_sha256":sha(__file__),
                                    "board_sha256":sha(board.__file__), "steps_sha256":sha(Path(__file__).with_name("steps.py"))})
    print(f"已生成 {args.out}，请用 verify.py 核验成片并回听。")


if __name__ == "__main__":
    run(main)
