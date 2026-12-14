"""对最终 MP4 解码，核对章节、字幕、语音、画面，生成可追溯复核记录。"""
import argparse
from bisect import bisect_right
import math
import os
from pathlib import Path
import re
import subprocess
import wave

import board
from mobile import Grid, inspect_movie
from steps import subtitles
from course import FPS, RATE, STEP, output, read, require, run, sha, sound, tab, write
from render import FOOT, H, W, Design, chapter_frames, find_ffmpeg, find_font

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")


def parse_srt(path):
    data = path.read_text(encoding="utf-8-sig").strip()
    require(data, "字幕为空")
    stamp_re = r"\d{2,}:[0-5]\d:[0-5]\d,\d{3}"
    def ms(t):
        h, m, s, n = map(int, re.split("[:,]", t))
        return ((h*60 + m)*60 + s)*1000 + n
    prior, result = 0, []
    for i, block in enumerate(re.split(r"\n[ \t]*\n+", data), 1):
        parts = block.splitlines()
        require(len(parts) >= 3 and parts[0].strip() == str(i), f"第 {i} 条 SRT 编号或正文异常")
        m = re.fullmatch(f"({stamp_re})\\s*-->\\s*({stamp_re})", parts[1].strip())
        require(m, f"第 {i} 条 SRT 时间格式错误")
        a, b = ms(m[1]), ms(m[2])
        caption = "\n".join(parts[2:]).strip()
        require(prior <= a < b and caption, f"第 {i} 条 SRT 重叠、倒序或为空")
        result.append((a, b, caption))
        prior = b
    return result


def timeline(path):
    plan = read(path)
    require(plan["fps"] == FPS and plan["rate"] == RATE and plan["cues"] and plan["chapters"], "需使用 24 格、24 kHz 的非空时间轴")
    keys, end, chapters = set(), 0, {}
    for c in plan["chapters"]:
        require(c["id"] not in chapters and c["start"] == end and c["start"] < c["end"], "章节时间轴不连续或 ID 重复")
        end = c["end"]
        chapters[c["id"]] = c
    require(end == plan["ticks"], "章尾与时间轴总长不符")
    end = audio_end = 0
    for q in plan["cues"]:
        k = q["id"]
        ch = chapters[q["chapter"]]
        require(k not in keys and max(end, ch["start"]) <= q["start"] < q["stop"]
                and max(audio_end,ch["start"]) <= q["speech"] < q["stop"] <= q["sub_end"] <= q["end"] <= ch["end"],
                f"{k} 时间、章节归属或唯一编号错误")
        if "onset_ms" in q or q["speech"] < q["start"]:
            # 导入的旧工程可以把画面放在 WAV 的前导静音内，需要显式说明实听词首。
            onset = q.get("onset_ms")
            require(type(onset) is int and 0 <= onset and (q["start"]-q["speech"])*1000 <= onset*FPS
                    and onset*RATE < q["samples"]*1000, f"{k} 字幕晚于录音起点，需提供并核对首词 onset_ms")
        audio_end = q["stop"]
        require(q["samples"] > 0 and q["stop"]-q["speech"] == (q["samples"]+STEP-1)//STEP, f"{k} 采样数与口播时长不符")
        previous = -1
        for action in q.get("actions",[]):
            tick = action["tick"]
            ms = action["ms"]
            if "onset_ms" in action:
                onset = action["onset_ms"]
                require(type(onset) is int and 0<=onset*RATE<q["samples"]*1000, f"{k} 发声标记越界")
            require(type(tick) is int and previous<tick<q["sub_end"]-q["start"], f"{k} 动作时序不正确")
            if previous<0:
                require(tick==0 and ms is None, f"{k} 缺起始状态")
            else:
                require(type(ms) is int and 0<=ms*RATE<q["samples"]*1000 and
                        tick==q["speech"]-q["start"]+(ms*FPS+999)//1000, f"{k} 动作与声音偏移不符")
            previous=tick
        if q.get("parts"):
            require({p["tick"] for p in q["parts"]} <= {a["tick"] for a in q.get("actions",[])},
                    f"{k} 字幕缺少对应时间点")
        keys.add(k)
        end = q["end"]
    return plan


def probe(movie, plan, subs, report, errors):
    import av
    with av.open(str(movie)) as f:
        require(f.streams.video and f.streams.audio, "成片缺少音轨或视频轨")
        v, a = f.streams.video[0], f.streams.audio[0]
        require(v.duration is not None and a.duration is not None, "轨道没有时长")
        marks = f.chapters()
        vt, at = float(v.duration * v.time_base), float(a.duration * a.time_base)
        shift = [(s.start_time or 0) * float(s.time_base) for s in (v, a)]
        report.update(video_seconds=vt, audio_seconds=at, start_seconds=shift, resolution=[v.width,v.height],
                      codecs=[v.codec_context.name,a.codec_context.name], chapter_count=len(marks),
                      subtitle_count=len(subs), audio_tracks=len(f.streams.audio))
        if abs(vt-at) > .055 or max(map(abs, shift)) > .05:
            errors.append("音画起点或时长差异超出容差")
        if subs and subs[-1][1] > vt*1000+2:
            errors.append("字幕超过视频结尾")
        if not plan:
            return
        expected = plan["ticks"]/FPS
        if abs(vt-expected) > .002 or abs(at-expected) > .04:
            errors.append("音画时长偏离计划")
        if len(marks) != len(plan["chapters"]):
            errors.append("章标数量与计划不符")
        for c, mark in zip(plan["chapters"], marks):
            if any(abs(float(mark[k]*mark["time_base"])-c[k]/FPS) > .0015 for k in ("start","end")) or mark["metadata"].get("title") != c["title"]:
                errors.append(f'{c["id"]} 章标文字或起止点错误')
        spans = list(subtitles(plan["cues"]))
        if len(subs) != len(spans):
            errors.append("字幕数量与时间轴的显示段不符")
        for (a, b, text), q in zip(subs, spans):
            if a != round(q["start"]*1000/FPS) or b != round(q["sub_end"]*1000/FPS) or text != q["caption"]:
                errors.append(f'{q["id"]} 字幕正文或起止点不符')


def lag_samples(actual, original):
    """估算实际声音相对母带的延迟，正值表示偏晚。长录音截取能量最高的一段。"""
    import numpy as np
    n = len(original)
    size = min(n, RATE*8)
    if size < n:
        blocks = original[:n//RATE*RATE].reshape(-1,RATE)
        peak = int(np.argmax(np.mean(blocks*blocks,axis=1)))*RATE
        start = max(0,min(n-size,peak-size//2))
        actual, original = actual[start:start+size], original[start:start+size]
    if not np.any(original) or not np.any(actual):
        return None
    length = 1 << (2*size-1).bit_length()
    spectrum = np.fft.rfft(actual,length)*np.fft.rfft(original,length).conj()
    values = np.fft.irfft(spectrum,length)
    limit = min(size//2, RATE*6//10)
    if not limit:
        return None
    search = np.r_[values[-limit:],values[:limit+1]]
    index = int(np.argmax(search))
    peak = search[index]
    # 排除同一峰附近的点。若别处有几乎等高的峰，重复音无法提供可靠偏移。
    radius = RATE//200
    search[max(0,index-radius):index+radius+1] = -np.inf
    if peak <= 0 or np.max(search) >= .995*peak or index in (0,len(search)-1):
        return None
    return index-limit


def onsets(samples):
    """5 毫秒短窗的静到动变化，仅作回听定位，不识别词义。"""
    import numpy as np
    width = RATE//200
    windows = samples[:len(samples)//width*width].reshape(-1,width)
    active = np.mean(windows*windows, axis=1) > (145/32768)**2
    return (np.flatnonzero(active & np.r_[True,~active[:-1]])*5).tolist() if len(active) else []


def sync_points(q, actual, original, lag):
    # 保存真实的首个发声点和后续转折。连续说话缺少静音时，不硬指定某个字。
    left, right = onsets(original), onsets(actual)
    actions = {a["tick"]:a for a in q.get("actions",[])}
    def nearest(series, target):
        if not series or target is None:
            return None
        found = min(series, key=lambda x: abs(x-target))
        return found if abs(found-target)<=100 else None
    for part in subtitles([q]):
        tick = part["start"]
        at = tick-q["start"]
        mark = actions.get(at,{})
        target = q.get("onset_ms") if not at else mark.get("onset_ms",mark.get("ms"))
        ref = left[0] if not at and left else nearest(left,target)
        decoded = nearest(right, ref)
        lead = None if decoded is None else round(decoded+(q["speech"]-tick)*1000/FPS,3)
        notes = []
        if lead is None:
            notes.append("未识别到相邻静音边界，回听连读")
        elif lead>125 or lead < -85:
            notes.append("检查提前显示或滞后")
        if target is not None and (ref is None or abs(target-ref)>50):
            notes.append("复核标记与发声位置")
        if lag is None:
            notes.append("波形偏移无法可靠估计")
        elif abs(lag)>1:
            notes.append("复核整句声音位置")
        yield [q["id"], tick, round(tick/FPS,6), mark.get("on",""), target, ref, decoded, lead,
               lag, "、".join(notes), part["caption"]]


def listen(args, plan, subs, report, errors, out):
    import numpy as np
    wanted = set(args.clips or [])
    rows = [["句 ID", "口播起点秒", "解码相关系数", "RMS", "绝对峰值", "技术提示", "字幕"]]
    corr_min, tested = None, 0
    sync_rows, lags = [], []
    if args.sync:
        require(plan, "--sync 需要 --timeline 与对应的逐句 WAV")
    all_clips = "*" in wanted
    issued, exported = set(), []
    if wanted:
        (out / "clips").mkdir()
    if plan:
        windows = [(q["id"], q["speech"] * STEP, q["samples"], q["caption"], q) for q in plan["cues"]]
    else:
        windows = [(str(i), a*24, (b-a)*24, text, None) for i,(a,b,text) in enumerate(subs,1)]
    cmd = [find_ffmpeg(args.ffmpeg), "-v", "error", "-xerror", "-nostdin", "-threads", "1", "-i", str(args.movie.resolve()),
           "-map", "0:a:0", "-ac", "1", "-af", "aresample=24000:async=1:first_pts=0", "-f", "s16le", "pipe:1"]
    pos, warnings, global_peak = 0, 0, 0.
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as p:
        try:
            def consume(n):
                nonlocal pos, global_peak
                while n is None or n:
                    nbytes = 1 << 18 if n is None else min(n*2, 1 << 18)
                    buf = p.stdout.read(nbytes)
                    if not buf:
                        break
                    pos += len(buf)//2
                    global_peak = max(global_peak, float(np.max(np.abs(np.frombuffer(buf,"<i2").astype("float32"))))/32768)
                    if n is not None:
                        n -= len(buf)//2
            for index,(k,start,n,caption,q) in enumerate(windows,1):
                require(pos <= start and 0 < n <= RATE*600, f"{k} 音频区间非法或超过单句上限")
                consume(start-pos)
                raw = p.stdout.read(n*2)
                require(pos == start and len(raw) == 2*n, f"{k} 解码音频短于预期")
                pos += n
                x = np.frombuffer(raw, "<i2").astype("float32") / 32768
                rms, peak = float(np.sqrt(np.mean(x*x))), float(np.max(np.abs(x)))
                global_peak = max(global_peak, peak)
                flags, corr = [], None
                if q:
                    wav = args.timeline.parent / q["wav"]
                    require(sha(wav) == q["sha256"], f"{k} 参照 WAV 指纹变化")
                    y = np.frombuffer(sound(wav), "<i2").astype("float32") / 32768
                    require(len(y) == n, f"{k} 参照长度与计划不符")
                    corr = float(np.sum(x*y) / max(math.sqrt(float(np.sum(x*x))*float(np.sum(y*y))), 1e-12))
                    if corr < .95:
                        errors.append(f"{k} 与参考录音相关系数 {corr:.5f}，请查错音轨、偏移或二次处理")
                        flags.append("语音不匹配")
                    corr_min = corr if corr_min is None else min(corr_min,corr)
                    if args.sync:
                        lag = lag_samples(x, y)
                        if lag is not None:
                            lags.append(abs(lag))
                        sync_rows.extend(sync_points(q,x,y,lag))
                if rms < .005:
                    flags.append("接近静音")
                if peak >= .999:
                    flags.append("近满幅")
                if flags:
                    warnings += 1
                if all_clips or k in wanted:
                    issued.add(k)
                    name = f"{index:05d}.wav"
                    with wave.open(str(out / "clips" / name), "wb") as w:
                        w.setparams((1,2,RATE,0,"NONE","NONE"))
                        w.writeframes(raw)
                    line = q or {}
                    exported.append(dict(id=k, file=name, sha256=sha(out / "clips" / name),
                        start=start/RATE, caption=caption, spoken=line.get("spoken", caption),
                        reading=line.get("reading", ""), risk=line.get("risk", ""), change=line.get("change", "")))
                rows.append([k, round(start/RATE,6), "" if corr is None else round(corr,7), round(rms,6), round(peak,6), "、".join(flags), caption])
                tested += 1
            consume(None)
            require(p.wait() == 0, "音轨解码失败")
        finally:
            if p.poll() is None:
                p.kill()
    require(not (wanted-{"*"}-issued), f"找不到指定片段 {sorted(wanted-{'*'}-issued)}")
    if abs(pos/RATE - report["audio_seconds"]) > .075:
        errors.append("音轨实际解码长度异常")
    if global_peak < .001:
        errors.append("整条音轨无有效声音")
    if exported:
        write(out / "clips" / "index.json", {"movie_sha256":report["movie_sha256"], "clips":exported})
    tab(out / "decoded.csv", rows)
    if args.sync:
        header = ["句 ID","显示格","整片显示秒","关键词","录音内标记毫秒","原音候选毫秒","解码候选毫秒",
                  "字幕领先毫秒","声音延后采样","回听提示","字幕"]
        tab(out/"sync.csv",[header,*sync_rows])
        leads = [row[7] for row in sync_rows if row[7] is not None]
        report["sync"] = dict(parts=len(sync_rows), estimated_lags=len(lags), max_abs_lag_samples=max(lags,default=None),
                              measured_parts=len(leads), min_lead_ms=min(leads,default=None),
                              max_lead_ms=max(leads,default=None), review_parts=sum(bool(r[9]) for r in sync_rows))
    report.update(audio_samples=pos, peak=global_peak, decoded_windows=tested, compared_wavs=tested if plan else 0,
                  minimum_correlation=corr_min, audio_warnings=warnings, exported_clips=len(issued))

def board_images(plan, root, design):
    """只在计划发生变化时重绘，停留中的每一帧也必须对应当前图示。"""
    import numpy as np
    by_ch = {c["id"]: [] for c in plan["chapters"]}
    for line in plan["cues"]:
        for a in line.get("frames", []):
            require(sha(root / a["image"]) == a["sha256"], f'{line["id"]} 图帧版本已变')
        by_ch[line["chapter"]].append(line)
    # 参考图从全范围灰度映射至编码器的有限范围亮度。
    lut = np.rint(np.arange(256)*219/255+16).astype("uint8")
    for i,ch in enumerate(plan["chapters"], 1):
        for k,im,_ in chapter_frames(design, plan, ch, i, by_ch[ch["id"]], root):
            yield ch["start"]+k, lut[np.asarray(im.convert("L"))[:FOOT]]


def video(args, plan, subs, report, errors, out, design):
    import av
    import numpy as np
    lines = plan["cues"] if plan else []
    cues = list(subtitles(lines))
    starts = [q["start"] for q in cues]
    expected, comparisons, worst = {}, 0, 0.
    step_total = 0
    board_frames = bad_boards = bad_captions = 0
    if design:
        images = board_images(plan, args.timeline.parent, design)
        current, upcoming = None, next(images, None)
        delta = np.empty((FOOT,W), dtype="int16")
    key_targets = {c["start"] for c in plan["chapters"]} if plan else set()
    anchors = []
    last = None
    for q in lines:
        changes = q.get("actions",[])
        if last!=q["scene"]:
            key_targets.add(q["start"])
        if args.step_shots and changes:
            for i, change in enumerate(changes):
                edge = q["start"]+changes[i+1]["tick"] if i+1<len(changes) else q["sub_end"]
                anchors.append(((edge-1)/FPS, q["id"]+" / "+str(i+1)))
        elif last != q["scene"] or args.step_shots:
            anchors.append(((q["speech"]+q["stop"])/(2*FPS), q["id"]))
        last = q["scene"]
        step_total += len(changes)
        if design and (changes or q.get("stage")):
            check = {0} | board.ticks(q) | {a["tick"] for a in q.get("frames",[])}
            for dt in check:
                expected[q["start"]+dt]=q
    if not cues:
        anchors = [((a+b)/2000, str(i)) for i,(a,b,_) in enumerate(subs,1)]
    if not anchors:
        anchors = [(i*60., str(i)) for i in range(math.ceil(report["video_seconds"]/60))]
    shots, rows, sheet = 0, [["图表页", "位置", "句 ID", "采样秒"]], None

    def sample(frame, until):
        nonlocal shots, sheet
        if not args.shots:
            return
        from PIL import Image
        while shots < len(anchors) and anchors[shots][0] < until:
            t, k = anchors[shots]
            code, pos = shots//12+1, shots%12
            if pos == 0:
                slots = min(12, len(anchors)-shots)
                sheet = Image.new("RGB", (480*min(slots,3), 270*math.ceil(slots/3)), "#E7E9E4")
            im = frame.to_image()
            im.thumbnail((480,270), Image.Resampling.LANCZOS)
            sheet.paste(im, (480*(pos%3)+(480-im.width)//2, 270*(pos//3)+(270-im.height)//2))
            rows.append([code, pos+1, k, round(t,6)])
            shots += 1
            if pos == 11 or shots == len(anchors):
                sheet.save(out / f"sheet-{code:03}.jpg", quality=92)

    prev, prev_time, frame_count, tested = None, -1, 0, 0
    smallest, seen, keyframes = 1., set(), set()
    mask, prior = None, -1
    exact_starts, exact_clear = set(), set()
    with av.open(str(args.movie)) as f:
        st = f.streams.video[0]
        st.codec_context.thread_count = 2
        grid = Grid(st.time_base)
        for fr in f.decode(st):
            require(fr.pts is not None and not fr.is_corrupt, f"损坏或无时间戳的视频帧 {frame_count}")
            require(fr.time_base == st.time_base, "解码时间基变化")
            grid.add(fr.pts, fr.key_frame)
            t = float(fr.pts*fr.time_base)
            require(t > prev_time and [fr.width,fr.height] == report["resolution"], f"视频帧顺序或尺寸错误 {frame_count}")
            if prev is not None:
                sample(prev,t)
            if fr.key_frame and abs(t*FPS-round(t*FPS)) < .02:
                keyframes.add(round(t*FPS))
            if design:
                require((fr.width,fr.height)==(W,H), "硬字幕版式不匹配")
                tick = round(t*FPS)
                if expected.pop(tick, None) is not None:
                    comparisons += 1
                while upcoming is not None and upcoming[0] <= tick:
                    current = upcoming[1]
                    upcoming = next(images, None)
                require(current is not None, "章首没有参照画面")
                if fr.format.name == "yuv420p" and fr.planes[0].line_size >= W:
                    yplane = np.ndarray((H,W), dtype="uint8", buffer=fr.planes[0], strides=(fr.planes[0].line_size,1))
                else:
                    yplane = fr.to_ndarray(format="yuv420p")[:H,:W]
                np.subtract(current,yplane[:FOOT],out=delta,dtype="int16")
                np.abs(delta, out=delta)
                mae = float(delta.mean()) * 255/219
                worst = max(worst, mae)
                board_frames += 1
                if mae>3.5 or np.count_nonzero(delta>56)>100:
                    if bad_boards < 10:
                        errors.append(f"主画面与脚本不符，第 {tick} 格，平均误差 {mae:.3f}")
                    bad_boards += 1
                i = bisect_right(starts, tick)-1
                if i >= 0 and tick < cues[i]["sub_end"]:
                    if i != prior:
                        mask = np.asarray(design.caption(cues[i]["caption"],cues[i]["layout"]).convert("L")) > 128
                        prior = i
                    actual = yplane[FOOT:] > 131
                    dice = 2*int(np.count_nonzero(actual & mask))/max(1, int(np.count_nonzero(actual))+int(np.count_nonzero(mask)))
                    smallest = min(smallest, dice)
                    if dice < .94:
                        if bad_captions < 10:
                            errors.append(f'{cues[i]["id"]} 硬字幕不符，帧 {frame_count}，重合分数 {dice:.4f}')
                        bad_captions += 1
                    seen.add(i)
                    if tick == cues[i]["start"]:
                        exact_starts.add(i)
                    tested += 1
                else:
                    if np.count_nonzero(yplane[FOOT:] > 131) > 20:
                        if bad_captions < 10:
                            errors.append(f'应当清屏，画面仍有残留字形，帧 {frame_count}')
                        bad_captions += 1
                    if i >= 0 and tick < cues[i]["end"] and tick == cues[i]["sub_end"]:
                        exact_clear.add(i)
            prev, prev_time = fr, t
            frame_count += 1
        require(frame_count and (not st.frames or st.frames==frame_count), "解码帧数与容器不符")
        sample(prev,report["video_seconds"]+.0001)
        report["decoded_grid"] = grid.finish(st.duration, plan["ticks"] if plan else None)
        if design and upcoming is not None:
            errors.append(f"末尾缺少计划画面，第 {upcoming[0]} 格")
    if expected:
        errors.append(f"缺少动作画面 {sorted(expected)[:20]}")
    if key_targets-keyframes:
        errors.append(f"章节或场景缺少关键帧 {sorted(key_targets-keyframes)[:20]}")
    if design:
        expected_clear = {i for i,q in enumerate(cues) if q["sub_end"] < q["end"]}
        if len(exact_starts) != len(cues) or exact_clear != expected_clear:
            errors.append(f"字幕边界不匹配，精确起点 {len(exact_starts)}/{len(cues)}，清屏 {len(exact_clear)}/{len(expected_clear)}")
    if design and len(seen) != len(cues):
        errors.append(f"缺少硬字幕图帧，已匹配 {len(seen)}/{len(cues)} 句")
    if args.shots:
        require(shots == len(anchors), "抽帧数量不足")
        tab(out / "sheets.csv", rows)
    report.update(decoded_video_frames=frame_count, key_targets=len(key_targets), sampled_scenes=shots,
                  checked_board_frames=board_frames, bad_board_frames=bad_boards, bad_caption_frames=bad_captions,
                  hard_caption_cues=len({cues[i]["id"] for i in seen}), hard_caption_states=len(seen),
                  action_count=step_total, checked_action_frames=comparisons, maximum_board_mae=round(worst,4) if board_frames else None,
                  hard_caption_frames=tested, caption_starts=len(exact_starts),
                  caption_clear_events=len(exact_clear), minimum_caption_dice=smallest if tested else None)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("movie", type=Path)
    cli.add_argument("out", type=Path, help="新建技术检验目录")
    cli.add_argument("--srt", type=Path, help="默认查找与 MP4 同名的字幕")
    cli.add_argument("--sync", action="store_true", help="用逐句 WAV 估算声音偏移和每段字幕相对发声的时间，输出 sync.csv")
    cli.add_argument("--mobile", action="store_true", help="旧片也严格采用本技能的手机交付规格，有工程与渲染记录时自动启用")
    cli.add_argument("--timeline", type=Path, help="逐句核对需要 timeline.json 和对应 WAV")
    cli.add_argument("--ffmpeg", type=Path)
    cli.add_argument("--font", type=Path, help="校对本工具生成的硬字幕时传入渲染所用字体")
    cli.add_argument("--shots", action="store_true", help="每个镜头生成一个缩略图。无计划时按字幕或每分钟取样")
    cli.add_argument("--clips", nargs="+", help="从成片导出指定句 ID，或 * 表示全部。无计划时用字幕序号")
    cli.add_argument("--step-shots", action="store_true",help="在每次关键动作完成时取样，含普通句")
    args = cli.parse_args()
    if args.step_shots:
        args.shots = True
    plan = timeline(args.timeline) if args.timeline else None
    path = args.srt or args.movie.with_suffix(".srt")
    subs = parse_srt(path) if args.srt or plan or path.is_file() else []
    errors = []
    report = {"movie_sha256":sha(args.movie), "mode":"与单句母带比对" if plan else "仅成片技术检查", "errors":errors,
              "limitations":"技术检查不能判断读音、语义、原文准确性或播放器的实际表现。仍需回听、看图、直开 MP4 和真机复核。"}
    receipt = args.movie.parent / "render.json"
    design = None
    if plan and receipt.is_file():
        data = read(receipt)
        require(sha(args.timeline) == data["timeline_sha256"], "成片与计划版本不一致")
        if data["movie_sha256"] != report["movie_sha256"]:
            errors.append("成片已改变，需核实版本")
        font = find_font(args.font)
        require(sha(font) == data["font_sha256"], "请用 --font 指定生成该片时的同一字体文件")
        design = Design(font)
        page = args.movie.parent / "study.html"
        if data.get("study_sha256") and (not page.is_file() or sha(page) != data["study_sha256"]):
            errors.append("配套学习页缺失或与渲染版本不符")
    with output(args.out) as out:
        probe(args.movie, plan, subs, report, errors)
        report["mobile"] = inspect_movie(args.movie, plan["ticks"] if plan else None)
        listen(args, plan, subs, report, errors, out)
        video(args, plan, subs, report, errors, out, design)
        issues = list(dict.fromkeys(report["mobile"]["errors"] + report["decoded_grid"]["errors"]))
        report["mobile_issues"] = issues
        if args.mobile or design:
            errors.extend(issues)
        alerts = report["audio_warnings"] or issues or report.get("sync",{}).get("review_parts")
        missing = []
        if not plan:
            missing.append("未与逐句 WAV 和计划字幕对位")
        if not design:
            missing.append("无配套时间轴或渲染凭据，未按模板逐帧核对主图和硬字幕")
        if not args.sync:
            missing.append("未估算发声点和波形延迟")
        report["unchecked"] = missing
        passed = "技术检查通过" if design else "已查项目通过，覆盖有限"
        report["status"] = "失败" if errors else ("有技术提示" if alerts else passed)
        write(out / "report.json", report)
    print(f'{report["status"]} · {report["decoded_video_frames"]} 帧 · {report["compared_wavs"]} 句波形比对 · {report["hard_caption_cues"]} 句硬字幕比对。')
    if report["action_count"]:
        print(f'共 {report["action_count"]} 个分步标记，比对 {report["checked_action_frames"]} 帧动作画面、{report["hard_caption_states"]} 个硬字幕状态。')
    print(f'解码最大帧跨度 {report["decoded_grid"]["max_span_s"]:.6f} 秒，主画面比对 {report["checked_board_frames"]} 帧。')
    if args.sync:
        check = report["sync"]
        print(f'发声位置候选 {check["measured_parts"]}/{check["parts"]} 段，标记 {check["review_parts"]} 段优先回听，详见 sync.csv。')
    if report["mobile_issues"]:
        print("本技能的手机规格有待核对项，请查看 report.json 的 mobile_issues。")
    for note in report["unchecked"]:
        print(note)
    print(report["limitations"])
    if errors:
        raise SystemExit(f"发现 {len(errors)} 个问题，请查看 {args.out / 'report.json'}")


if __name__ == "__main__":
    run(main)
