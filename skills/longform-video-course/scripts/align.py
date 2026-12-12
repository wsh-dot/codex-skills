"""在本地录音上定位关键词，生成带音频指纹、可回听校正的毫秒表。"""
import argparse
from array import array
import sys
import os
from pathlib import Path
import unicodedata

from course import FPS, RATE, lines, read, require, run, script, sha, sound, subset, voice_file, write
from steps import signature


def tokens(pieces):
    """保留数字内部的小数点，允许识别器把“3.5”拆成三个词。"""
    seq = [(c,i) for i,text in enumerate(pieces)
           for c in unicodedata.normalize("NFKC",text).casefold() if not c.isspace()]
    chars, owners = [], []
    for j,(c,i) in enumerate(seq):
        numeric = 0<j<len(seq)-1 and seq[j-1][0].isdigit() and seq[j+1][0].isdigit()
        if c.isalnum() or c in "%+-−=×÷" or (numeric and c=="."):
            chars.append(c)
            owners.append(i)
        elif numeric and c not in ",，":
            chars.append(" ")
            owners.append(i)
    return "".join(chars), owners


def normalize(text):
    return tokens([text])[0]


def locate(beat, words):
    """只定位词首。重复词需要明确第几次，无法确定时保持未定。"""
    queries = {normalize(beat["on"]), normalize(beat.get("asr",""))} - {""}
    chars, owners = tokens(w["text"] for w in words)
    positions = set()
    for query in queries:
        start=0
        while (pos := chars.find(query, start)) >= 0:
            start = pos + len(query)
            if query[0].isdigit() and pos and (chars[pos-1].isdigit() or chars[pos-1]=="."):
                continue
            if query[-1].isdigit() and start<len(chars) and (chars[start].isdigit() or chars[start]=="."):
                continue
            positions.add(pos)
    hits=sorted(positions)
    take = beat.get("take",1)
    if not hits or take>len(hits):
        return None, "转写中未定位"
    if len(hits)>1 and "take" not in beat:
        return None, "出现多次，请选 take 或回听填写"
    pos = hits[take-1]
    if pos and owners[pos-1]==owners[pos]:
        return None, "落在一个识别词内部，请回听"
    w = words[owners[pos]]
    return w["start_ms"], "候选，需回听" if w["score"]>=.65 else "低置信，优先回听"


def after_pause(ms, end_ms, pcm):
    """仅修正词首覆盖长静音的候选。保留原识别时间，供回听推翻。"""
    start = max(0, ms-50)
    until = min(end_ms,ms+850,len(pcm)*1000//RATE)
    windows = []
    for t in range(start,until-9,10):
        block=pcm[t*RATE//1000:(t+10)*RATE//1000]
        windows.append((t,sum(x*x for x in block)/len(block)))
    if not windows:
        return ms
    cutoff = max(30**2,min(230**2,max(x for _,x in windows)*.0015))
    quiet = 0
    for t, level in windows:
        if level<cutoff:
            quiet+=1
        else:
            if quiet>=12 and t-10*quiet<=ms+80:
                return max(ms,t-10)
            quiet=0
    return ms


def suggest(q, words, buf):
    pcm=array("h",buf)
    if sys.byteorder!="little":
        pcm.byteswap()
    samples=len(pcm)
    marks, last = [], -1
    for beat in q["beats"][1:]:
        ms, note = locate(beat, words)
        raw = ms
        if ms is not None:
            word = next(w for w in words if w["start_ms"]==ms)
            ms = after_pause(ms,word["end_ms"],pcm)
            if ms!=raw:
                note += "，已避开长停顿"
            tick = (ms*FPS+999)//1000
            if ms < 0 or ms*RATE >= samples*1000 or tick<=last:
                ms, note = None, "超出录音、倒序或同一时间格，请回听后校正"
            else:
                last = tick
        marks.append(dict(on=beat["on"], ms=ms, suggested_ms=ms, raw_ms=raw, asr_note=note))
    return marks


def recognize(model, path, language):
    segments,_ = model.transcribe(str(path), language=language, task="transcribe", temperature=0.,
                                  beam_size=4, condition_on_previous_text=False, word_timestamps=True,
                                  vad_filter=False)
    return [dict(text=w.word, start_ms=round(w.start*1000), end_ms=round(w.end*1000),
                 score=round(w.probability,4)) for seg in segments for w in (seg.words or [])]


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("manifest",type=Path)
    cli.add_argument("out",type=Path,help="新建 JSON 文件。校正 marks 中的 ms，不要改指纹、词序或 suggested_ms")
    cli.add_argument("--voices",type=Path)
    cli.add_argument("--model",type=Path,help="本机 faster-whisper 模型目录。省略时生成空白时间表")
    cli.add_argument("--language",default="zh")
    cli.add_argument("--scenes",nargs="+")
    cli.add_argument("--previous",type=Path,help="只沿用音频与关键词签名完全一致的时间点")
    args=cli.parse_args()
    require(not args.out.exists(), f"输出已存在 {args.out}")
    source=args.manifest.resolve()
    doc=subset(script(source),args.scenes)
    voices=read(args.voices)["voices"] if args.voices else {}
    folder=args.voices.resolve().parent if args.voices else source.parent
    prior=read(args.previous)["cues"] if args.previous else {}
    model=None
    result, remaining, reused = {}, 0, 0
    for _,_,q in lines(doc):
        if len(q.get("beats", [])) < 2 or "timing_sha256" in q:
            continue
        path, rec=voice_file(q, source.parent, voices, folder)
        fingerprint=sha(path)
        k=q["id"]
        require(rec is None or rec.get("sha256")==fingerprint, f"{k} 录音已变，请更新配音索引")
        sig=signature(q)
        old=prior.get(k, {})
        same=old.get("sha256")==fingerprint and old.get("signature")==sig
        if same and all(m.get("ms") is not None for m in old.get("marks",[])) and len(old.get("marks",[]))==len(q["beats"])-1:
            result[k]=old
            reused+=1
            continue
        buf=sound(path)
        n=len(buf)//2
        words=[]
        if args.model:
            if model is None:
                require((args.model/"model.bin").is_file(),"需要本地 faster-whisper 模型目录")
                os.environ.setdefault("HF_HUB_OFFLINE","1")
                from faster_whisper import WhisperModel
                model=WhisperModel(str(args.model.resolve()),device="cpu",compute_type="int8",
                                   cpu_threads=3,num_workers=1,local_files_only=True)
            words=recognize(model,path,args.language)
        marks=suggest(q,words,buf)
        if same:
            for i, prev in enumerate(old.get("marks",[])):
                if i<len(marks) and prev.get("ms") is not None and prev.get("on")==marks[i]["on"]:
                    marks[i]=prev
        need=sum(m["ms"] is None for m in marks)
        remaining+=need
        result[k]=dict(sha256=fingerprint,signature=sig,spoken=q["spoken"],duration_ms=round(n*1000/RATE,3),
                       marks=marks,words=words)
        print(f"{k}　{len(marks)} 个点，待填 {need}",flush=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    write(args.out,dict(version=1,cues=result))
    print(f"已输出 {len(result)} 句，复用 {reused} 句，待填 {remaining} 处。ms 从原 WAV 起点算，含开头静音。请回听后再排片。")


if __name__=="__main__":
    run(main)
