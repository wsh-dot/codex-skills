"""从 PDF 建档，检查课程清单，用真实语音写同一条时间轴。Python 3.10+。"""
import argparse
import csv
import hashlib
import json
import math
import os
import re
import tempfile
import wave
from contextlib import contextmanager
from pathlib import Path

FPS, RATE = 24, 24000
STEP = RATE // FPS


def require(test, message):
    if not test:
        raise ValueError(message)


def run(main):
    try:
        main()
    except (OSError, EOFError, ValueError, KeyError, TypeError, wave.Error, ImportError, RuntimeError) as e:
        raise SystemExit(f"未完成 · {e or type(e).__name__}") from None


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def digest(data):
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def read(path):
    def unique(pairs):
        val = {}
        for k, v in pairs:
            require(k not in val, f"JSON 键重复 {k}")
            val[k] = v
        return val
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique)


def write(path, data):
    with Path(path).open("x", encoding="utf-8", newline="\n") as f:
        f.write(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, indent=2))


def tab(path, rows):
    # 数据来自课稿，防止用表格软件打开时把正文识别成公式。
    def cell(s):
        return "'" + s if isinstance(s, str) and s.lstrip().startswith(("=", "+", "-", "@")) else s
    with Path(path).open("x", encoding="utf-8-sig", newline="") as f:
        csv.writer(f).writerows([cell(v) for v in row] for row in rows)


@contextmanager
def output(folder):
    folder = folder.resolve()
    require(not folder.exists(), f"输出已存在，请用新目录 {folder}")
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent, prefix=".course-") as tmp:
        work = Path(tmp) / "result"
        work.mkdir()
        yield work
        require(not folder.exists(), f"输出已被占用 {folder}")
        work.rename(folder)


def relative(path, root):
    try:
        return Path(os.path.relpath(path, root)).as_posix()
    except ValueError:  # Windows 跨卷，只在本地工程清单里保留位置
        return str(path)


def stamp(ticks):
    ms = round(ticks * 1000 / FPS)
    hours, rem = divmod(ms, 3600000)
    minutes, rem = divmod(rem, 60000)
    return f"{hours:02d}:{minutes:02d}:{rem//1000:02d},{rem%1000:03d}"


def inventory(args):
    import fitz
    src, root = args.pdf.resolve(), args.out.resolve()
    with fitz.open(str(src)) as doc, output(root) as tmp:
        require(doc.is_pdf and not doc.needs_pass and len(doc), "请提供可读取的 PDF")
        n = len(doc)
        png = set()
        if args.images == "all":
            png = set(range(1, n + 1))
        elif args.images != "none":
            for piece in args.images.split(","):
                a, _, b = piece.partition("-")
                lo, hi = int(a), int(b or a)
                require(1 <= lo <= hi <= n, f"图像页码越界 {piece}")
                png.update(range(lo, hi + 1))
        source = dict(file=relative(src, root), sha256=sha(src), pages=n, excluded=[])
        rows = [["PDF 物理页", "文件页标签", "非空字符", "提取提示", "图表候选", "已核图", "原文要点与条件", "去向或排除理由"]]
        for i, page in enumerate(doc, 1):
            text = page.get_text("text", sort=True)
            write(tmp / f"{i:04}.txt", text)
            count = len(re.sub(r"\s", "", text))
            risky = count < 80 or "�" in text
            hints = list(dict.fromkeys(re.findall(r"(?:图|表|Figure|Table)\s*\d+(?:[.-]\d+)?", text, re.I)))
            rows.append([i, page.get_label(), count, "需看原图或 OCR" if risky else "", " / ".join(hints), "", "", ""])
            if i in png:
                scale = min(2.3, 2400 / max(page.rect.width, page.rect.height))
                page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False).save(str(tmp / f"{i:04}.png"))
        write(tmp / "source.json", source)
        tab(tmp / "pages.csv", rows)
    print(f"已提取 {n} 页，导出 {len(png)} 张页图。图表候选包含交叉引用，须按原图核对。")


def string(obj, key, where):
    val = obj.get(key)
    require(isinstance(val, str) and val.strip() and not re.search(r"[\0-\x1f]", val),
            f"{where} 的 {key} 应为单行非空文字")
    return val


def group(obj, field, where, empty=False):
    val = obj.get(field, [] if empty else None)
    require(isinstance(val, list) and (empty or val), f"{where} 的 {field} 必须是{'非空' if not empty else ''}数组")
    return val


def items(obj, field, where, ids):
    for x in group(obj, field, where):
        require(isinstance(x, dict), f"{where} 的 {field} 应包含对象")
        key = string(x, "id", field)
        require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,80}", key) and key not in ids, f"编号无效或重复 {key}")
        ids.add(key)
        yield x


def ticks(x, where, cap=3600):
    require(type(x) is int and 0 <= x <= cap, f"{where} 须为 0 至 {cap} 的整数时钟格")
    return x


def number(x):
    return type(x) in (int, float) and math.isfinite(x)


def script(path):
    from steps import check_stage, check_cue
    data = read(path)
    require(isinstance(data, dict) and data.get("version") == 1, "需使用 version 1 清单")
    string(data, "title", "课程")
    if "minutes" in data:
        r = data["minutes"]
        require(isinstance(r, list) and len(r) == 2 and all(number(i) for i in r) and 0 <= r[0] <= r[1], "minutes 须为 [最短分钟, 最长分钟]")
    ids, page_map, excluded, evidence, used = set(), set(), set(), {}, set()
    src = data.get("source")
    if src is not None:
        require(isinstance(src, dict) and type(src.get("pages")) is int and 0 < src["pages"] <= 1000000, "缺失或无效的 PDF 总页数")
        original = path.parent / string(src, "file", "source")
        require(sha(original) == src.get("sha256"), "原文指纹变化，先重新建档核对版本")
        import fitz
        with fitz.open(str(original)) as doc:
            require(len(doc) == src["pages"], "声明页数与 PDF 不一致")
        for row in group(src, "excluded", "source", True):
            require(isinstance(row, dict), "excluded 需要每组的页码和原因")
            string(row, "reason", "excluded")
            for p in group(row, "pages", "excluded"):
                require(type(p) is int and 1 <= p <= src["pages"] and p not in excluded, f"排除页无效或重复 {p}")
                excluded.add(p)
    for e in items(data, "evidence", "课程", ids):
        key = e["id"]
        evidence[key] = e
        for k in ("label", "point", "limit", "mode"):
            string(e, k, key)
        require(e["mode"] in ("teach", "show", "companion", "omit"), f"{key} 去向不明")
        if e["mode"] in ("companion", "omit"):
            string(e, "reason", key)
        for p in group(e, "pages", key, src is None):
            require(type(p) is int and p > 0 and (src is None or p <= src["pages"]), f"{key} 页码越界 {p}")
            page_map.add(p)
    if src is not None:
        require(not page_map & excluded, f"引用了已排除页 {sorted(page_map & excluded)}")
        missing = set(range(1, src["pages"] + 1)) - page_map - excluded
        require(not missing, f"物理页没有去向 {sorted(missing)[:50]}")
    for c in items(data, "chapters", "课程", ids):
        string(c, "title", c["id"])
        ticks(c.get("intro", 48), c["id"])
        for s in items(c, "scenes", c["id"], ids):
            string(s, "title", s["id"])
            if "tag" in s:
                string(s, "tag", s["id"])
            require(s.get("pacing","auto") in ("auto","recorded"), f'{s["id"]} pacing 只接受 auto 或 recorded')
            stage, state = s.get("stage"), {}
            if "stage" in s:
                check_stage(stage, s["id"])
            for q in items(s, "cues", s["id"], ids):
                key = q["id"]
                q.setdefault("spoken", string(q, "caption", key))
                string(q, "spoken", key)
                state = check_cue(q, stage, state, path.parent)
                if not stage and not any("image" in b for b in q.get("beats", [])) and ("frames" not in q or "heading" in q):
                    string(q, "heading", key)
                for opt in ("detail", "pinyin", "wav"):
                    if opt in q:
                        string(q, opt, key)
                if "speed" in q:
                    require(number(q["speed"]) and .5 <= q["speed"] <= 2, f"{key} speed 不在 0.5 至 2 之间")
                refs = group(q, "refs", key)
                for ref in refs:
                    require(isinstance(ref, str) and ref in evidence and evidence[ref]["mode"] in ("teach", "show"), f"{key} 无可用依据 {ref}")
                    used.add(ref)
                require(len(set(refs)) == len(refs), f"{key} 重复引用")
                ticks(q.get("pause", 0), key)
                require(type(q.get("quiz", False)) is bool, f"{key} quiz 应为布尔值")
                if q.get("quiz"):
                    require(q.get("pause", 0) >= 12, f"{key} 自测需预留至少 12 格，给播放器暂停")
                if "bars" in q:
                    chart = q["bars"]
                    require(isinstance(chart, dict) and "frames" not in q and number(chart.get("max")) and chart["max"] > 0,
                            f"{key} 条形图需要正数 max，不能与图帧混用")
                    string(chart, "unit", key)
                    bars = group(chart, "rows", key)
                    require(len(bars) <= 3, f"{key} 每幅条形图最多三行")
                    for row in bars:
                        require(isinstance(row, list) and len(row) == 2 and isinstance(row[0], str) and row[0].strip()
                                and number(row[1]) and 0 <= row[1] <= chart["max"], f"{key} 条形图超范围或格式有误")
                if "frames" in q:
                    require(not ("heading" in q or "detail" in q), f"{key} 请在图帧内画标题和说明，避免文字丢失")
                    last = -1
                    for a in group(q, "frames", key):
                        require(isinstance(a, dict), f"{key} 帧格式错误")
                        at = ticks(a.get("tick"), key, 100000)
                        require(at > last and (last >= 0 or at == 0), f"{key} 图帧须从 0 递增")
                        last = at
                        image = path.parent / string(a, "image", key)
                        require(image.is_file(), f"{key} 缺图 {image}")
    orphan = [k for k, e in evidence.items() if k not in used and e["mode"] in ("teach", "show")]
    require(not orphan, f"重点未关联任何句子 {orphan}")
    return data


def subset(data, scenes):
    """只为试制选择完整场景。检查原始清单后再筛，片段不继承整课时长限制。"""
    if not scenes:
        return data
    wanted = set(scenes)
    chapters, used, found = [], set(), set()
    for ch in data["chapters"]:
        selected = [s for s in ch["scenes"] if s["id"] in wanted]
        if selected:
            chapters.append(dict(ch, scenes=selected))
            for s in selected:
                found.add(s["id"])
                used.update(k for q in s["cues"] for k in q["refs"])
    require(found==wanted, f"找不到指定场景 {sorted(wanted-found)}")
    return dict(data, chapters=chapters, evidence=[e for e in data["evidence"] if e["id"] in used])


def lines(data):
    for c in data["chapters"]:
        for s in c["scenes"]:
            for q in s["cues"]:
                yield c, s, q


def risk(q):
    t, spoken = q["caption"], q["spoken"]
    tests = [
        ("数字或计量", r"[0-9%‰×÷−=/±√^]|[零〇两二三四五六七八九十百千万亿点分之]{2,}|一[倍成万百千亿]"),
        ("外文或符号", r"[A-Za-zα-ωΑ-Ω]"),
        ("多音或连读", r"[行重调还长得差识解率]|[图表式期第]一|为一|工作簿|是十|不[是能可]"),
        ("限定与否定", r"仅|除非|不|未|没有|至多|至少|大约|约为|条件|假设|前提|最高|最低")
    ]
    tags = [name for name, pat in tests if re.search(pat, t + " " + spoken)]
    if t != spoken:
        tags.append("口播异写")
    if "pinyin" in q:
        tags.append("指定读音")
    if len(t) > 42:
        tags.append("长句")
    return "、".join(tags)


def speech_input(q):
    return digest([q["spoken"], q.get("pinyin"), q.get("speed")])

def voice_file(q, base, catalog, folder):
    k = q["id"]
    if "wav" in q:
        return (base / q["wav"]).resolve(), None
    entry = catalog.get(k)
    require(isinstance(entry, dict) and entry.get("input") == speech_input(q), f"{k} 缺配音或口播文本、读音、语速已变。请重建配音索引")
    return (folder / entry["wav"]).resolve(), entry


def sound(path):
    with wave.open(str(path), "rb") as f:
        require((f.getframerate(), f.getnchannels(), f.getsampwidth(), f.getcomptype()) == (RATE, 1, 2, "NONE"), f"需要 24 kHz 单声道 PCM16 {path}")
        n = f.getnframes()
        require(0 < n <= RATE * 600, f"空音频或单句过长 {path}")
        buf = f.readframes(n)
        require(len(buf) == n * 2 and buf.count(0) < len(buf), f"WAV 截断或纯静音 {path}")
        return buf


def diff_plan(plan, base, retired):
    require(base.get("fps") == FPS and isinstance(base.get("cues"), list), "旧时间轴格式不匹配")
    old = {q["id"]: q for q in base["cues"]}
    require(len(old) == len(base["cues"]), "旧时间轴存在重复句 ID")
    keys = {q["id"] for q in plan["cues"]}
    lost = old.keys() - keys
    require(isinstance(retired, dict) and set(retired) == lost, f"请逐项核实旧句缺失及 retired 理由 {sorted(lost)}")
    require(all(isinstance(v, str) and v.strip() for v in retired.values()), "删句必须写清原因")
    rows = [["句 ID", "变化", "旧起点", "新起点", "旧字幕", "新字幕", "删除理由"]]
    for q in plan["cues"]:
        k = q["id"]
        b = old.get(k)
        if b is None:
            tags = ["新增"]
        else:
            q["old_start"] = b["start"]
            same = b["sha256"] == q["sha256"]
            tags = [label for key, label in [("caption", "字幕"), ("spoken", "口播稿"), ("sha256", "录音"), ("visual", "画面")]
                    if b.get(key) != q.get(key)]
            if same and "input" in b and b["input"] != q["input"]:
                tags.append("稿音不一致待复核")
                q["risk"] += " 口播设置变而音频未变"
            if not tags:
                tags.append("仅移位" if b["start"] != q["start"] else "沿用")
        q["change"] = "、".join(tags)
        rows.append([k, q["change"], stamp(b["start"]) if b else "", stamp(q["start"]), b["caption"] if b else "", q["caption"], ""])
    for k in sorted(lost):
        rows.append([k, "移除", stamp(old[k]["start"]), "", old[k]["caption"], "", retired[k]])
    return rows


def srt(cues):
    from steps import subtitles
    return "\n\n".join(f'{i}\n{stamp(q["start"])} --> {stamp(q["sub_end"])}\n{q["caption"]}' for i, q in enumerate(subtitles(cues), 1)) + "\n"


def metadata(plan):
    def esc(s):
        return re.sub(r"([\\;#=])", r"\\\1", s)
    tags = [";FFMETADATA1", "title=" + esc(plan["title"])]
    for ch in plan["chapters"]:
        tags += ["[CHAPTER]", "TIMEBASE=1/1000", "START=" + str(round(ch["start"]*1000/FPS)),
                 "END=" + str(round(ch["end"]*1000/FPS)), "title=" + esc(ch["title"])]
    return "\n".join(tags) + "\n"


def ledgers(path, plan):
    review = [["句 ID", "章节", "镜头", "开始", "口播", "字幕", "拼音参考", "需留意", "变化", "依据 ID", "音频 SHA256",
               "回听范围与结论", "问题与处理", "原文和画面核对"]]
    mapping = {}
    for q in plan["cues"]:
        review.append([q["id"], q["chapter"], q["scene"], stamp(q["start"]), q["spoken"], q["caption"], q.get("reading", ""),
                       q["risk"], q.get("change", ""), " ".join(q["refs"]), q["sha256"], "", "", ""])
        for k in q["refs"]:
            mapping.setdefault(k, []).append(q["id"] + " " + stamp(q["start"]))
    table = [["依据 ID", "物理页", "定位", "要点", "结论边界", "拟定去向", "句 ID 与时间", "补充说明或理由", "实际呈现检查"]]
    for e in plan["evidence"]:
        table.append([e["id"], ",".join(map(str, e.get("pages", []))), e["label"], e["point"], e["limit"],
                      e["mode"], " | ".join(mapping.get(e["id"], [])), e.get("reason", ""), ""])
    for group in plan.get("excluded", []):
        table.append(["", ",".join(map(str, group["pages"])), "原文范围", "", "", "excluded", "", group["reason"], ""])
    if any("actions" in q for q in plan["cues"]):
        from steps import rows
        tab(path / "steps.csv", rows(plan))
    tab(path / "review.csv", review)
    tab(path / "coverage.csv", table)


def revision_tables(root, plan, base):
    def durations(d):
        by_ch = {c["id"]: [] for c in d["chapters"]}
        for q in d["cues"]:
            by_ch[q["chapter"]].append(q)
        summary = {}
        for ch in d["chapters"]:
            lines = by_ch[ch["id"]]
            span = (ch["end"] - ch["start"]) * STEP
            intro = (ch.get("body", lines[0]["start"] if lines else ch["end"]) - ch["start"]) * STEP
            audio = sum(q["samples"] for q in lines)
            rounded = sum((q["stop"]-q["speech"])*STEP for q in lines)
            summary[ch["id"]] = [ch["title"], len({q["scene"] for q in lines}), len(lines),
                intro, audio, rounded-audio, span-rounded-intro, span]
        return summary

    current, old = durations(plan), durations(base) if base else {}
    rows = [["章 ID", "章节", "场景", "句数", "片头秒", "原句 WAV 秒", "补零秒", "其余间隔秒", "本版秒", "旧版秒", "净增秒"]]
    def seconds(n):
        return round(n/RATE, 6)
    for k in dict.fromkeys([*current, *old]):
        row = current.get(k) or [old[k][0], 0, 0, 0, 0, 0, 0, 0]
        before = old[k][-1] if k in old else 0
        rows.append([k, *row[:3], *map(seconds,row[3:]), seconds(before) if base else "", seconds(row[-1]-before) if base else ""])
    prior = base["ticks"] if base else 0
    totals = [sum(r[i] for r in current.values()) for i in range(1, 8)]
    rows.append(["", "合计", *totals[:2], *map(seconds,totals[2:]), seconds(prior*STEP) if base else "",
                 seconds((plan["ticks"]-prior)*STEP) if base else ""])
    tab(root / "duration.csv", rows)
    if base and "evidence" in base:
        table = [["依据 ID", "变化", "旧去向", "新去向", "旧依据与条件", "新依据与条件"]]
        def entries(d):
            return {e["id"]:e for e in d["evidence"]}
        prev, after = entries(base), entries(plan)
        def desc(e):
            return json.dumps(e, ensure_ascii=False, sort_keys=True) if e else ""
        if base.get("source_sha256") != plan.get("source_sha256"):
            table.append(["", "原文版本", "", "", base.get("source_sha256",""), plan.get("source_sha256","")])
        if base.get("excluded",[]) != plan.get("excluded",[]):
            table.append(["", "排除页", "", "", desc(base.get("excluded")), desc(plan.get("excluded"))])
        for k in dict.fromkeys([*prev, *after]):
            a, b = prev.get(k,{}), after.get(k,{})
            if a != b:
                table.append([k, "新增" if not a else ("移除" if not b else "变更"),
                              a.get("mode",""), b.get("mode",""), desc(a), desc(b)])
        tab(root / "coverage-changes.csv", table)


def build(args):
    source = args.manifest.resolve()
    from steps import compile_steps, prepare_stage
    scenes = getattr(args, "scenes", None)
    timing_path = getattr(args, "timings", None)
    require(not (scenes and args.baseline), "样片只包含指定场景，请勿与整课基线比删句")
    doc, root = subset(script(source), scenes), args.out.resolve()
    data = read(timing_path) if timing_path else {"version":1,"cues":{}}
    require(data.get("version")==1 and isinstance(data.get("cues"),dict), "关键词时间表格式错误")
    vm = args.voices.resolve() if args.voices else source
    catalog = read(vm)["voices"] if args.voices else {}
    plan = dict(version=1, title=doc["title"], fps=FPS, rate=RATE, evidence=doc["evidence"], chapters=[], cues=[],
                manifest=relative(source, root), manifest_sha256=sha(source))
    if scenes:
        plan["sample_scenes"] = list(dict.fromkeys(scenes))
    if timing_path:
        plan.update(timings=relative(timing_path.resolve(), root), timings_sha256=sha(timing_path))
    if doc.get("source"):
        plan["source_sha256"] = doc["source"]["sha256"]
        plan["excluded"] = doc["source"].get("excluded", [])
    pos = 0
    with output(root) as tmp:
        master = tmp / "course.wav"
        with wave.open(str(master), "wb") as dest:
            dest.setparams((1, 2, RATE, 0, "NONE", "NONE"))

            def rest(n):
                nonlocal pos
                dest.writeframesraw(bytes(n * STEP * 2))
                pos += n

            for idx, ch in enumerate(doc["chapters"], 1):
                row = dict(id=ch["id"], title=f'{idx:02d}  {ch["title"]}', start=pos)
                plan["chapters"].append(row)
                rest(ch.get("intro", 48))
                row["body"] = pos
                for j, scene in enumerate(ch["scenes"]):
                    state = {}
                    stage = prepare_stage(scene)
                    recorded = scene.get("pacing")=="recorded"
                    for i, q in enumerate(scene["cues"]):
                        wav, rec = voice_file(q, source.parent, catalog, vm.parent)
                        pcm = sound(wav)
                        n = len(pcm) // 2
                        fingerprint = sha(wav)
                        require(rec is None or rec.get("sha256") == fingerprint, f'{q["id"]} 配音文件与索引不符')
                        line = dict(q, chapter=ch["id"], scene=scene["id"], title=scene["title"], tag=scene.get("tag", ""),
                                    wav=relative(wav, root), sha256=fingerprint, samples=n, start=pos, risk=risk(q),
                                    input=speech_input(q), reading=rec["reading"] if rec else q.get("pinyin", ""))
                        if not recorded:
                            rest(3 if i else 6)
                        line["speech"] = pos
                        if "onset_ms" in q:
                            require(q["timing_sha256"] == fingerprint, f'{q["id"]} 录音已更换，请重新核对首个发声点')
                            ms = q["onset_ms"]
                            require(ms*RATE < n*1000, f'{q["id"]} 首个发声点超出录音时长')
                            # 不裁掉 WAV 中的前导静音。取离发声点最近一格的前一格，最早从原录音开始。
                            line["start"] = pos + max(0,(ms*FPS+500)//1000-1)
                            if plan["cues"] and plan["cues"][-1]["chapter"]==ch["id"]:
                                prev = plan["cues"][-1]
                                # 连续讲解让旧字幕保持至切换点。明确要求清屏的停顿继续留白。
                                if prev["sub_end"]==prev["end"]:
                                    prev["sub_end"] = line["start"]
                                prev["end"] = line["start"]
                        length = (n + STEP - 1) // STEP
                        dest.writeframesraw(pcm + bytes((STEP*length - n)*2))
                        pos += length
                        line["stop"] = pos
                        if not recorded:
                            rest(6 if q["caption"].endswith(("？", "?")) else 5)
                        line["sub_end"] = pos
                        rest(q.get("pause", 0))
                        if not recorded and i + 1 == len(scene["cues"]):
                            rest(28 if j + 1 == len(ch["scenes"]) else 14)
                        line["end"] = pos
                        state = compile_steps(q, line, stage, state, data["cues"])
                        for frame in line.get("frames", []):
                            require(frame["tick"] < line["sub_end"] - line["start"], f'{q["id"]} 图帧超出字幕显示时段')
                            image = (source.parent / frame["image"]).resolve()
                            frame.update(image=relative(image, root), sha256=sha(image))
                        art = [[a["tick"], a["sha256"]] for a in line["frames"]] if line.get("frames") else None
                        elements = [row["title"], line["title"], line["tag"], line.get("heading"), line.get("detail"), art, line["refs"]]
                        if "bars" in line:
                            elements.append(line["bars"])
                        if "actions" in line or "stage" in line:
                            elements.extend(line.get(k) for k in ("stage","initial","actions","parts"))
                        line["visual"] = digest(elements)
                        plan["cues"].append(line)
                row["end"] = pos
            require(dest.getnframes() == pos * STEP, "样本总数与时间轴不符")
        plan.update(ticks=pos, master_sha256=sha(master))
        if "minutes" in doc and not scenes:
            lo, hi = doc["minutes"]
            require(lo*60*FPS <= pos <= hi*60*FPS, f"实长 {stamp(pos)} 不在 {lo} 至 {hi} 分钟内，请复核讲解密度、漏句和停顿")
        base = read(args.baseline) if args.baseline else None
        if base is not None:
            tab(tmp / "changes.csv", diff_plan(plan, base, doc.get("retired", {})))
        revision_tables(tmp, plan, base)
        ledgers(tmp, plan)
        write(tmp / "course.srt", "\ufeff" + srt(plan["cues"]))
        write(tmp / "chapters.ffmeta", metadata(plan))
        write(tmp / "timeline.json", plan)
    print(f'{len(plan["chapters"])} 章，{len(plan["cues"])} 句，实长 {stamp(pos)}。请核对 review.csv 和 coverage.csv。')


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="action", required=True)
    inv = sub.add_parser("inventory", help="本地提取 PDF 物理页、文本与原图")
    inv.add_argument("pdf", type=Path)
    inv.add_argument("out", type=Path)
    inv.add_argument("--images", default="all", help="all / none / 1,3-5")
    lint = sub.add_parser("check", help="核对清单、引用和漏页，尚无需配音")
    lint.add_argument("manifest", type=Path)
    make = sub.add_parser("plan", help="按真实 WAV 编排、输出复核表和字幕")
    make.add_argument("manifest", type=Path)
    make.add_argument("out", type=Path)
    make.add_argument("--voices", type=Path, help="narrate.py 生成的索引")
    make.add_argument("--baseline", type=Path, help="旧版 timeline.json")
    make.add_argument("--timings", type=Path, help="align.py 产生并经回听校正的关键词表")
    make.add_argument("--scenes", nargs="+", help="只排指定场景 ID，用于独立样片")
    args = cli.parse_args()
    if args.action == "inventory":
        inventory(args)
    elif args.action == "plan":
        build(args)
    else:
        doc = script(args.manifest)
        cues = list(lines(doc))
        print(f'{len(doc["chapters"])} 章，{len(cues)} 句，{len(doc["evidence"])} 条依据，{sum(bool(risk(q)) for _, _, q in cues)} 句有提示。')
        print("已检查结构与引用，内容仍需核对。" if doc.get("source") else "未绑定 PDF，只检查了清单内部关系。")


if __name__ == "__main__":
    run(main)
