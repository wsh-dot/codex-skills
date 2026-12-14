"""共享分步脚本、语音标记、图形状态和字幕的时间约定。仅依赖标准库。"""
import re
from pathlib import Path

from course import FPS, RATE, digest, number, require, string

KINDS = {
    "bars": {"max", "unit", "labels", "cells"},
    "grid": {"count", "columns", "labels"},
    "flow": {"labels"},
    "formula": {"terms"},
}


def check_stage(stage, key):
    require(isinstance(stage, dict) and isinstance(stage.get("kind"), str) and stage["kind"] in KINDS,
            f"{key} stage.kind 需要 bars、grid、flow 或 formula")
    kind = stage["kind"]
    extra = set(stage) - KINDS[kind] - {"kind", "label", "note", "motion"}
    require(not extra, f"{key} 不识别的 stage 字段 {sorted(extra)}")
    for name in ("label", "note"):
        if name in stage:
            string(stage, name, key)
    speed = stage.get("motion", 7)
    require(type(speed) is int and 0 <= speed <= 24, f"{key} motion 需要 0 至 24 格")
    names = stage.get("terms" if kind == "formula" else "labels")
    lo, hi = {"bars": (1, 3), "grid": (3, 3), "flow": (2, 5), "formula": (2, 14)}[kind]
    require(isinstance(names, list) and lo <= len(names) <= hi and all(
        isinstance(s, str) and s.strip() and not re.search(r"[\x00-\x1f]", s) for s in names),
        f"{key} {kind} 需要 {lo} 至 {hi} 项非空名称或公式片段")
    if kind == "bars":
        string(stage, "unit", key)
        require(number(stage.get("max")) and stage["max"] > 0, f"{key} 条形图缺少正数量程 max")
        n = stage.get("cells", 0)
        require(type(n) is int and 0 <= n <= 36, f"{key} cells 应为 0 至 36")
    if kind == "grid":
        n, cols = stage.get("count"), stage.get("columns")
        require(type(n) is int and type(cols) is int and 1 <= n <= 288 and 1 <= cols <= 24
                and n <= cols * 12, f"{key} 网格最多 24 列 12 行，检查 count 与 columns")


def transition(stage, state, patch, key):
    """只替换有改动的属性。每个事件存一份可直接跳转的状态。"""
    kind = stage["kind"]
    require(isinstance(patch, dict) and patch, f"{key} show 应为非空对象")
    allowed = {"focus", "hint", "math", "through" if kind == "formula" else "values"}
    if kind == "bars":
        allowed.add("gap")
    require(set(patch) <= allowed, f"{key} {kind} 不支持 {sorted(set(patch)-allowed)}")
    obj = {**state, **patch}
    for k in ("hint", "math"):
        if obj.get(k) != "" and k in obj:
            string(obj, k, key)
    n = len(stage.get("labels", stage.get("terms")))
    focus = obj.get("focus", 0)
    require(type(focus) is int and 0 <= focus <= n, f"{key} focus 用 1 至 {n} 指定目标，0 取消")
    if kind == "formula":
        through = obj.get("through", 0)
        require(type(through) is int and focus <= through <= n, f"{key} through 超界或焦点指向尚未展开的项")
        return obj
    values = obj.get("values", [None] * n)
    require(isinstance(values, list) and len(values) == n, f"{key} values 长度应同 labels，未揭示项用 null")
    if kind == "bars":
        require(all(x is None or number(x) and 0 <= x <= stage["max"] for x in values), f"{key} 条形图数值越界")
        require(type(obj.get("gap", False)) is bool, f"{key} gap 需要布尔值")
        if obj.get("gap"):
            require(n == 2 and None not in values and values[0] >= values[1],
                    f"{key} gap 用于两行比较，第一行应不小于第二行")
    if kind == "flow":
        require(all(x is None or isinstance(x, str) and x.strip() and not re.search(r"[\x00-\x1f]", x)
                    for x in values), f"{key} flow 内容应为短文本或 null")
    if kind == "grid":
        total, hit, miss = values
        require(all(x is None or type(x) is int and 0 <= x <= stage["count"] for x in values)
                and (hit is None or total is not None and hit <= total)
                and (miss is None or hit is not None and miss == total-hit),
                f"{key} 网格需要 [总数, 已有, 缺失]，已知项应满足 总数−已有=缺失")
    return obj


def check_cue(q, stage, state, folder):
    key = q["id"]
    require(not ({"actions", "parts", "initial", "stage"} & set(q)), f"{key} 清单请用 beats，stage 写在场景上")
    beats = q.get("beats", [{}])
    require(isinstance(beats, list) and beats and all(isinstance(b, dict) for b in beats), f"{key} beats 为空或格式错误")
    images = any("image" in b for b in beats)
    if stage or images:
        require(not any(x in q for x in ("frames", "bars", "heading", "detail")), f"{key} 分步舞台或图片不可混用旧画面字段")
    if images:
        require(not stage and "image" in beats[0], f"{key} 首步须有图片，图片与 stage 只能选一种")
    timed = beats[1:]
    manual = "timing_sha256" in q or any("ms" in b for b in timed)
    if "onset_ms" in q:
        require(type(q["onset_ms"]) is int and q["onset_ms"]>=0 and "timing_sha256" in q,
                f"{key} 首个发声点 onset_ms 需用非负整数毫秒并绑定 timing_sha256")
    if manual:
        require((timed or "onset_ms" in q) and re.fullmatch("[0-9a-f]{64}", str(q.get("timing_sha256",""))) and
                all(type(b.get("ms")) is int and b["ms"] >= 0 for b in timed),
                f"{key} 内嵌 ms 需同时写入 timing_sha256 和首步之后的全部时间，或用 align.py 生成时间表")
    texts = []
    for i, b in enumerate(beats):
        where = f"{key} 第 {i+1} 步"
        unknown = set(b) - {"text", "append", "show", "image", "on", "asr", "take", "ms"}
        require(not unknown, f"{where} 不认识 {sorted(unknown)}")
        require(not i or any(k in b for k in ("show", "text", "image")), f"{where} 没有动作")
        if not i:
            require(not {"on","asr","take","ms"} & set(b), f"{where} 随句开始，不设时间")
        elif not manual or "on" in b:
            string(b, "on", where)
        if "asr" in b:
            string(b, "asr", where)
        take = b.get("take", 1)
        require(type(take) is int and take >= 1, f"{where} take 为第几次出现，从 1 开始")
        if "image" in b:
            image = folder / string(b, "image", where)
            require(image.is_file(), f"{where} 缺图片 {image}")
        if "show" in b:
            require(stage, f"{where} show 需要在场景配置 stage")
            state = transition(stage, state, b["show"], where)
        if "text" in b:
            texts.append(string(b, "text", where))
        if "append" in b:
            require(type(b["append"]) is bool and "text" in b and (not b["append"] or len(texts)>1),
                    f"{where} append 需要上一段文字与本段新增文字")
    if texts:
        require("text" in beats[0] and "".join(texts) == q["caption"],
                f"{key} 需从首步开始写 text，各段拼接后必须等于完整 caption，含空格和标点")
    return state


def signature(q):
    marks = [{k:b[k] for k in ("on","asr","take","text","append") if k in b} for b in q["beats"]]
    return digest([q["caption"], q["spoken"], marks])


def positions(q, line, timings):
    """首步从句首起，其余按原 WAV 毫秒向上取到首个可显示的时间格。"""
    key = q["id"]
    yield 0, None, "句首"
    if len(q["beats"]) < 2:
        return
    if "timing_sha256" in q:
        require(q["timing_sha256"] == line["sha256"], f"{key} 录音已更换，请回听后更新 ms 与 timing_sha256")
        marks = q["beats"][1:]
    else:
        row = timings.get(key)
        require(isinstance(row, dict), f"{key} 缺关键词时间，请运行 align.py 后向 plan 传 --timings")
        require(row.get("sha256")==line["sha256"] and row.get("signature")==signature(q),
                f"{key} 录音、关键词或文字发生变化，请重新定位并回听")
        marks = row.get("marks")
        require(isinstance(marks, list) and len(marks)==len(q["beats"])-1, f"{key} 标记数量不符")
    prior = 0
    for i, (mark, beat) in enumerate(zip(marks, q["beats"][1:]), 2):
        where = f"{key} 第 {i} 步"
        require(isinstance(mark, dict) and mark.get("on")==beat.get("on"), f"{where} 关键词错位")
        ms = mark.get("ms")
        require(type(ms) is int and 0 <= ms*RATE < line["samples"]*1000,
                f"{where} {beat.get('on','')} 的 ms 未填写或超出原始录音时长，请回听")
        tick = line["speech"]-line["start"] + (ms*FPS+999)//1000
        require(prior < tick < line["sub_end"]-line["start"], f"{where} 时间倒序或同格，请合并相邻动作")
        prior = tick
        yield tick, ms, "手工" if "timing_sha256" in q or ms != mark.get("suggested_ms") else "识别候选"


def prepare_stage(scene):
    """同一个场景共用算式栏。提前量好最长的内容，等式补全时左边留在原位。"""
    stage = scene.get("stage")
    if not stage:
        return None
    hints, maths = set(), set()
    hint = math = ""
    for q in scene["cues"]:
        for b in q.get("beats", []):
            show = b.get("show", {})
            hint = show.get("hint", hint)
            math = show.get("math", math)
            if math:
                maths.add(math)
                if hint:
                    hints.add(hint)
    if not maths:
        return stage
    return dict(stage, footer={"math":sorted(maths), "hint":sorted(hints)})


def compile_steps(q, line, stage, state, timings):
    if stage:
        line.update(stage=stage, initial=state)
    if "beats" not in q:
        return state
    line.pop("beats", None)
    parts, actions = [], []
    for b, (tick, ms, source) in zip(q["beats"], positions(q, line, timings)):
        action = dict(tick=tick, ms=ms, on=b.get("on",""), source=source)
        if "show" in b:
            state = transition(stage, state, b["show"], q["id"])
            action["state"] = state
        if "image" in b:
            line.setdefault("frames", []).append(dict(tick=tick, image=b["image"]))
        if "text" in b:
            added = b["text"]
            if b.get("append"):
                text = parts[-1]["raw"] + added
            else:
                text = added
            parts.append(dict(tick=tick, raw=text, append=b.get("append",False)))
        actions.append(action)
    line["actions"] = actions
    if parts:
        # 追加时让前半句停在同一位置，保留完整原句用于检索和听校。
        layout = ""
        for p in reversed(parts):
            text = p.pop("raw").strip()
            p["text"] = text
            if layout and layout.startswith(text):
                p["layout"] = layout
            if p.pop("append"):
                layout = layout or text
            else:
                layout = ""
        line["parts"] = parts
    return state


def subtitles(cues):
    """展开字幕状态。原始句 ID、整句录音和自测时段保持独立。"""
    for q in cues:
        parts = q.get("parts") or [{"tick":0,"text":q["caption"]}]
        for i,p in enumerate(parts):
            start = q["start"] + p["tick"]
            stop = q["start"] + parts[i+1]["tick"] if i+1 < len(parts) else q["sub_end"]
            require((i or start==q["start"]) and start < stop <= q["sub_end"] and p["text"].strip(),
                    f"{q.get('id','')} 字幕段时间或内容不正确")
            yield dict(id=q.get("id",""), start=start, sub_end=stop, end=stop if i+1<len(parts) else q.get("end",stop),
                       caption=p["text"], layout=p.get("layout",""))


def rows(plan):
    yield ["句 ID","步骤","画面起点","口播起点","原声毫秒","触发词","定位方式","显示字幕","图示状态或图片","音频 SHA256","回听与改动"]
    from course import stamp
    for q in plan["cues"]:
        captions = {p["start"]:p["caption"] for p in subtitles([q])}
        images = {fr["tick"]: Path(fr["image"]).name for fr in q.get("frames",[])}
        txt = ""
        for i, a in enumerate(q.get("actions",[]),1):
            t = q["start"]+a["tick"]
            txt = captions.get(t,txt)
            yield [q["id"], i, stamp(t), stamp(q["speech"]), a["ms"], a["on"], a["source"], txt,
                   images.get(a["tick"],str(a.get("state",""))), q["sha256"], ""]
