"""直接检查本地 MP4 的手机交付规格。可选离线浏览器实播，另留真机验收记录。"""
import argparse
import hashlib
from pathlib import Path
import struct

from course import FPS, output, require, run, sha, tab, write

PROFILE = "h264-24cfr-aac-v1"
MAX_GOP = 4 * FPS


def front_index(path):
    """只跳读 MP4 顶层盒头，不在音视频内容里搜索 moov 字符。"""
    size = path.stat().st_size
    pos, index = 0, False
    with path.open("rb") as f:
        while pos + 8 <= size:
            f.seek(pos)
            length, kind = struct.unpack(">I4s", f.read(8))
            header = 8
            if length == 1:
                if pos + 16 > size:
                    return False
                length, = struct.unpack(">Q", f.read(8))
                header = 16
            elif length == 0:
                length = size - pos
            if length < header or length > size - pos:
                return False
            if kind == b"mdat":
                return index
            if kind == b"moov":
                index = True
            pos += length
    return False


class Grid:
    """按有理时间基核对第 n 帧是否落在 n/24 秒。也能独立检查解码后的显示顺序。"""
    def __init__(self, base):
        self.base = base
        self.factor = base.numerator * FPS
        self.unit = base.denominator
        self.count = self.off = self.long = self.gap = self.gop = 0
        self.previous = self.key = self.gap_start = None
        self.examples = []

    def add(self, pts, key, duration=None):
        n = self.count
        wrong = pts is None or pts * self.factor != n * self.unit
        bad_span = duration is not None and duration * self.factor != self.unit
        self.off += wrong
        self.long += bad_span
        if (wrong or bad_span) and len(self.examples) < 5:
            self.examples.append(dict(index=n, pts=pts, duration=duration, expected_s=round(n/FPS, 6)))
        if pts is not None:
            if self.previous is not None and pts - self.previous > self.gap:
                self.gap, self.gap_start = pts - self.previous, self.previous
            if duration and duration > self.gap:
                self.gap, self.gap_start = duration, pts
            if key:
                if self.key is not None:
                    self.gop = max(self.gop, pts - self.key)
                self.key = pts
            self.previous = pts
        self.count += 1

    def finish(self, duration, expected=None):
        if self.previous is not None and duration - self.previous > self.gap:
            self.gap, self.gap_start = duration - self.previous, self.previous
        if self.key is not None:
            self.gop = max(self.gop, duration - self.key)
        errors = []
        if not self.count or self.off or self.long or duration*self.factor != self.count*self.unit:
            errors.append(f"未满足从零开始的 {FPS} fps 恒定帧距，偏位 {self.off}，包时长异常 {self.long}，检查缺帧或长停帧")
        if expected is not None and self.count != expected:
            errors.append(f"实测 {self.count} 帧，计划 {expected} 格")
        if self.key is None or self.gop*self.factor > MAX_GOP*self.unit:
            errors.append("缺少关键帧或关键帧间隔超过 4 秒")
        return dict(count=self.count, time_base=str(self.base), off_grid=self.off,
                    wrong_durations=self.long, max_span_s=float(self.gap*self.base),
                    span_start_s=float((self.gap_start or 0)*self.base),
                    max_gop_s=float(self.gop*self.base), examples=self.examples, errors=errors)


class AudioDigest:
    """把包边界、原始时间戳与数据一起散列。保留 AAC 编码预卷的负时间戳。"""
    def __init__(self, stream):
        self.base = stream.time_base
        self.hasher = hashlib.sha256(stream.codec_context.extradata or b"")
        self.count = 0
        self.end = None
        self.gaps = 0

    def add(self, packet):
        require(packet.pts is not None and packet.dts is not None, "音频包缺少时间戳")
        if packet.duration <= 0 or (self.end is not None and packet.pts != self.end):
            self.gaps += 1
        self.end = packet.pts + packet.duration
        self.hasher.update(struct.pack(">qqqQ", packet.pts, packet.dts, packet.duration, packet.size))
        self.hasher.update(bytes(packet))
        self.count += 1

    def result(self):
        return dict(packets=self.count, time_base=str(self.base), discontinuities=self.gaps,
                    timed_sha256=self.hasher.hexdigest())


def audio_digest(path):
    import av
    with av.open(str(path)) as f:
        require(len(f.streams.audio) == 1, "音频参照须有一条明确的原音轨")
        stream = f.streams.audio[0]
        value = AudioDigest(stream)
        for packet in f.demux(stream):
            if packet.size:
                value.add(packet)
        return value.result()


def inspect_movie(path, expected=None):
    """快速扫包。规格针对本技能的无 B 帧成片，不能据此判定其他规格的文件已损坏。"""
    import av
    errors = []
    front = front_index(path)
    if not front:
        errors.append("MP4 索引没有放在媒体数据之前，请检查 faststart")
    with av.open(str(path)) as f:
        require(f.streams.video and f.streams.audio, "需要音视频双轨")
        v, a = f.streams.video[0], f.streams.audio[0]
        require(v.duration and a.duration, "缺少音视频时长")
        if len(f.streams.video) != 1 or len(f.streams.audio) != 1:
            errors.append("存在多个视频或音频轨，需确认播放器实际选择的轨道")
        vt, at = float(v.duration * v.time_base), float(a.duration * a.time_base)
        if v.name != "h264" or v.pix_fmt != "yuv420p" or a.name != "aac" or a.rate != 48000:
            errors.append("交付规格要求 H.264、yuv420p 和 48 kHz AAC")
        if v.has_b_frames:
            errors.append("包含 B 帧，解码包顺序可能不同于显示顺序，另用 verify.py 核对解码帧")
        if v.start_time != 0 or a.start_time != 0 or abs(vt-at) > .04:
            errors.append("音画起点不为零或轨道时长相差超过 40 毫秒")
        chapters = [float(c["start"]*c["time_base"]) for c in f.chapters()]
        targets = {0} | {round(s*FPS) for s in chapters}
        grid, audio = Grid(v.time_base), AudioDigest(a)
        for p in f.demux(v, a):
            if not p.size:
                continue
            if p.stream.index == v.index:
                grid.add(p.pts, p.is_keyframe, p.duration)
                if p.is_keyframe and p.pts is not None:
                    targets.discard(round(p.pts*v.time_base*FPS))
            else:
                audio.add(p)
        video = grid.finish(v.duration, expected)
        errors.extend(video["errors"])
        if targets:
            errors.append(f"开头或章首缺关键帧，格号 {sorted(targets)[:12]}")
        if audio.gaps or not audio.count:
            errors.append(f"音频包缺失或时序不连续，异常数 {audio.gaps}")
        return dict(profile=PROFILE, errors=errors, front_index=front, video=video, audio=audio.result(),
                    video_seconds=vt, audio_seconds=at, chapter_starts_s=chapters,
                    codecs=[v.name, v.pix_fmt, a.name, a.rate], has_b_frames=bool(v.has_b_frames),
                    reported_rate=str(v.average_rate), tracks=[len(f.streams.video),len(f.streams.audio)])


def checks(out, fingerprint, chapters, points):
    rows = [["成片 SHA-256", "设备、系统、播放器版本", "文件来源和音频输出", "检查项", "参考秒",
             "实际时间码", "听到的原话", "看到的硬字幕", "画面对象及变化", "结论", "复测记录"]]
    cases = [("原文件冷启动及连续播放", 0), ("横屏与竖屏，暂停后继续", ""),
             ("先前跳再回拖，听首个词", ""), ("1、1.5、2 倍速，恢复原速", ""),
             ("最后一句和自然结束", ""), ("接收端副本与原文件分别测试", "")]
    cases += [("跨过章界连续播放", s) for s in chapters if s > 0]
    cases += [("复现点前后，核对上一句、当前句、下一句", s) for s in points]
    for test, t in cases:
        rows.append([fingerprint, "", "", test, t, "", "", "", "", "待核验", ""])
    tab(out / "device.csv", rows)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("movie", type=Path)
    cli.add_argument("out", type=Path, help="新的检查目录")
    cli.add_argument("--same-audio", type=Path, help="仅在要求原封保留音轨时，传入参照 MP4")
    cli.add_argument("--at", type=float, nargs="+", default=[], help="需复现的位置，单位为秒")
    cli.add_argument("--browser", type=Path, help="本地支持 H.264 的 Chrome 或 Edge 可执行文件")
    args = cli.parse_args()
    movie = args.movie.resolve(strict=True)
    require(movie.is_file(), "仅检查本地文件")
    data = inspect_movie(movie)
    require(all(0 <= t < data["video_seconds"] for t in args.at), "复现位置应在影片范围内")
    data.update(movie_sha256=sha(movie), browser=None, device_review="待真机核验",
                limits="仅检查交付规格和实际执行的实播样本。不能证明发音、语义、扬声器延迟或真机兼容性。")
    if args.same_audio:
        reference = args.same_audio.resolve(strict=True)
        require(reference.is_file() and not reference.samefile(movie), "请指定另一份音频参照文件")
        data["reference_sha256"] = sha(reference)
        data["same_audio"] = audio_digest(reference) == data["audio"]
        if not data["same_audio"]:
            data["errors"].append("音频包、时间基、时间戳或解码配置与指定参照不同")
    with output(args.out) as out:
        checks(out, data["movie_sha256"], data["chapter_starts_s"], args.at)
        if args.browser:
            try:
                from playback import exercise
                data["browser"] = exercise(movie, args.browser, data, args.at, out)
                data["errors"].extend(data["browser"]["errors"])
            except Exception as e:
                data["errors"].append(f"浏览器实播未完成，请检查依赖、路径和解码支持。{e}")
        data["status"] = "需排查" if data["errors"] else ("扫包与浏览器抽测通过" if data["browser"] else "扫包通过")
        if data["browser"] and data["browser"]["retried_runs"] and not data["errors"]:
            data["status"] = "浏览器复播通过，首测有掉帧或等待"
        write(out / "mobile.json", data)
    print(f'{data["status"]} · {data["video"]["count"]} 个视频包 · 最大帧跨度 {data["video"]["max_span_s"]:.6f} 秒')
    print(data["limits"])
    if data["errors"]:
        raise SystemExit(f'发现 {len(data["errors"])} 项，请查看 {args.out / "mobile.json"}')


if __name__ == "__main__":
    run(main)
