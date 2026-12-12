"""可选的本地普通话适配器。适用 Kokoro int8 multi-lang v1.1 的指定文件布局。"""
import argparse
import collections
import os
import re
import tempfile
import wave
from pathlib import Path

from course import RATE, digest, lines, read, relative, require, run, script, sha, sound, speech_input, write, subset

PUNCT = {"，": ",", "、": ",", "。": ".", "？": "?", "！": "!", "：": ",", "；": ",",
         ",": ",", ".": ".", "?": "?", "!": "!"}
SYLLABLE = re.compile(r"[a-zv]+[1-5]")


def split_syllables(text, size, where):
    seq = text.split()
    require(len(seq) == size and all(SYLLABLE.fullmatch(s) for s in seq),
            f"{where} 拼音需要 {size} 个带调号的音节，用空格隔开，轻声记 5")
    return seq


def infer_lexicon(path):
    # 根据模型自己的单字表推断读音表，尽量选多字共同支持的映射。
    from pypinyin import lazy_pinyin, Style
    choices = collections.defaultdict(collections.Counter)
    for row in path.read_text(encoding="utf-8").splitlines():
        parts = row.split()
        if len(parts) < 3 or len(parts[0]) != 1 or parts[-1] not in ("1", "2", "3", "4", "5"):
            continue
        p = lazy_pinyin(parts[0], style=Style.TONE3, neutral_tone_with_five=True)
        if len(p) == 1 and SYLLABLE.fullmatch(p[0]) and p[0][-1] == parts[-1]:
            choices[p[0][:-1]]["".join(parts[1:-1])] += 1
    return {k: v.most_common(1)[0][0] for k, v in choices.items()}


def phonemes(q, terms, lex, tokens):
    from pypinyin import lazy_pinyin, Style
    text = re.sub(r"""[\s“”‘’《》"']""", "", q["spoken"])
    bad = set(re.sub(r"[\u3400-\u9fff]", "", text)) - set(PUNCT)
    require(not bad, f'{q["id"]} 请把口播中的 {sorted(bad)} 改写为自然的中文读法，保留原字幕')
    letters = [i for i, c in enumerate(text) if c not in PUNCT]
    require(letters, f'{q["id"]} 无可读的汉字')
    py = lazy_pinyin(text, style=Style.TONE3, neutral_tone_with_five=True, tone_sandhi=True, errors=lambda x: list(x))
    require(len(py) == len(text), f'{q["id"]} 拼音和原字未对齐')
    if "pinyin" in q:
        for i, part in zip(letters, split_syllables(q["pinyin"], len(letters), q["id"])):
            py[i] = part
    else:
        # 从左往右取最长的匹配短语，避免被子串第二次覆盖。
        i = 0
        while i < len(text):
            term = next((x for x in terms if text.startswith(x, i)), None)
            if term is None:
                i += 1
            else:
                py[i:i+len(term)] = terms[term]
                i += len(term)
    phones = []
    for c, p in zip(text, py):
        if c in PUNCT:
            phones.append(PUNCT[c])
        else:
            require(SYLLABLE.fullmatch(p) and p[:-1] in lex, f'{q["id"]} 缺少 {c} 的音节 {p}，请指定整句 pinyin 或补充 --lexicon')
            phones.append(lex[p[:-1]] + p[-1])
    ph = "".join(phones)
    require(0 < len(ph) <= 510, f'{q["id"]} 音素过长，按意群分句')
    require(set(ph) <= tokens.keys(), f'{q["id"]} 模型词表不支持 {set(ph) - tokens.keys()}')
    return " ".join(py), ph


def encode(path, x):
    import numpy as np
    require(x.size > 2400 and np.isfinite(x).all(), "音频过短或有非有限值")
    nz = np.flatnonzero(np.abs(x) > max(.002, float(abs(x).max()) * .008))
    require(nz.size, "引擎产生了静音")
    # 保留约 80/100 毫秒的边缘保护，不从首音或尾音开始淡化。
    x = x[max(0, int(nz[0])-1920):int(nz[-1])+2400].astype("float32")
    x *= .10 / max(1e-6, float(np.sqrt(np.mean(x*x))))
    loud = np.abs(x) > .66
    x[loud] = np.sign(x[loud]) * (.66 + .16 * np.tanh((np.abs(x[loud])-.66)/.16))
    n = min(160, len(x) // 3)
    ramp = np.linspace(0, 1, n)
    x[:n] *= ramp
    x[-n:] *= ramp[::-1]
    with wave.open(str(path), "wb") as w:
        w.setparams((1, 2, RATE, 0, "NONE", "NONE"))
        w.writeframes(np.rint(x * 32767).astype("<i2").tobytes())


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("manifest", type=Path)
    cli.add_argument("index", type=Path, help="新建 JSON 配音索引，不能覆盖旧版")
    cli.add_argument("--model", type=Path, required=True, help="本地已获授权的模型目录")
    cli.add_argument("--cache", type=Path, help="按内容复用 WAV，默认放在索引同级的 voice-cache")
    cli.add_argument("--terms", type=Path, help="词组到带调数字拼音的 JSON")
    cli.add_argument("--lexicon", type=Path, help="补充模型映射 JSON，无调拼音到不含声调的模型符号")
    cli.add_argument("--speaker", type=int, default=20)
    cli.add_argument("--speed", type=float, default=1.04)
    cli.add_argument("--preview", action="store_true", help="仅输出读音预览，不合成。预览不可供 plan 使用")
    cli.add_argument("--scenes", nargs="+", help="只为指定的样片场景 ID 配音")
    args = cli.parse_args()
    require(not args.index.exists(), f"索引已存在 {args.index}")
    doc = subset(script(args.manifest.resolve()), args.scenes)
    require(.5 <= args.speed <= 2, "请检查语速")
    imports = read(args.terms) if args.terms else {}
    require(isinstance(imports, dict) and all(re.fullmatch(r"[\u3400-\u9fff]+", k) and isinstance(v, str) for k, v in imports.items()), "词典应为中文词组到拼音串的映射")
    terms = {k: split_syllables(imports[k], len(k), k) for k in sorted(imports, key=len, reverse=True)}
    base = args.model.resolve()
    lex = infer_lexicon(base / "lexicon-zh.txt")
    if args.lexicon:
        lex.update(read(args.lexicon))
    rows = (base / "tokens.txt").read_text(encoding="utf-8").splitlines()
    tokens = {k: int(v) for row in rows if row.strip() for k, v in [row.rsplit(" ", 1)]}
    jobs = []
    for _, _, q in lines(doc):
        if "wav" in q:
            continue
        reading, ph = phonemes(q, terms, lex, tokens)
        jobs.append((q, reading, ph))
    require(jobs, "清单内各句已有外部 wav，直接运行 course.py plan")
    args.index.parent.mkdir(parents=True, exist_ok=True)
    if args.preview:
        write(args.index, {"preview": [{"id": q["id"], "spoken": q["spoken"], "reading": r, "phones": ph} for q, r, ph in jobs]})
        print(f"已预览 {len(jobs)} 句，未合成。")
        return

    import numpy as np
    import onnxruntime as ort
    model, styles = base / "model.int8.onnx", base / "voices.bin"
    info = [sha(model), sha(styles), sha(base / "tokens.txt"), ort.__version__, sha(__file__)]
    bank = np.memmap(styles, mode="r", dtype="<f4").reshape(-1, 510, 256)
    require(0 <= args.speaker < len(bank), f"声线编号范围 0 至 {len(bank) - 1}")
    cache = (args.cache or args.index.parent / "voice-cache").resolve()
    cache.mkdir(parents=True, exist_ok=True)
    session, results, made = None, {}, 0
    for q, reading, ph in jobs:
        speed = q.get("speed", args.speed)
        name = digest([info, args.speaker, speed, ph])
        path = cache / (name + ".wav")
        check = cache / (name + ".json")
        if not (path.is_file() and check.is_file() and read(check).get("sha256") == sha(path)):
            if session is None:
                opts = ort.SessionOptions()
                opts.intra_op_num_threads = 2
                opts.inter_op_num_threads = 1
                session = ort.InferenceSession(str(model), sess_options=opts, providers=["CPUExecutionProvider"])
            seq = [tokens[c] for c in ph]
            x = session.run(None, dict(tokens=np.array([[0] + seq + [0]], np.int64),
                style=bank[args.speaker, len(seq)-1:len(seq)], speed=np.array([speed], np.float32)))[0].reshape(-1)
            with tempfile.TemporaryDirectory(dir=cache) as tmp:
                clip, meta = Path(tmp) / "clip.wav", Path(tmp) / "meta.json"
                encode(clip, x)
                sound(clip)
                write(meta, dict(sha256=sha(clip)))
                os.replace(clip, path)
                os.replace(meta, check)
            made += 1
        results[q["id"]] = dict(wav=relative(path, args.index.resolve().parent), sha256=sha(path),
                                input=speech_input(q), reading=reading, phones=ph, speed=speed)
        if len(results) % 25 == 0:
            print(f"已处理 {len(results)}/{len(jobs)}", flush=True)
    write(args.index, dict(model_sha256=info[0], speaker=args.speaker, voices=results))
    print(f"共 {len(results)} 句，新合成 {made} 句，复用 {len(results) - made} 句。请按实际听感核音。")


if __name__ == "__main__":
    run(main)
