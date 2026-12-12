"""固定舞台的四种教学图。只在步骤改变时重绘，停留时复用画面。"""
from functools import lru_cache
from course import require

INK, TEAL, BLUE, MUTED = "#112F34", "#006F63", "#2D4E60", "#466263"
RUST, AMBER, GHOST, MINT = "#A84216", "#F5CAA4", "#DDE5DF", "#CCE9E0"
LEFT, RIGHT = 122, 1798


def mix(a, b, f):
    return round(a + (b-a)*f)


def motion_points(q):
    """相邻动作不会抢用同一时段。时间格相对句子画面起点。"""
    stage = q.get("stage")
    if not stage:
        return []
    steps = [a for a in q.get("actions",[]) if "state" in a]
    state = q["initial"]
    points = []
    for i,a in enumerate(steps):
        t = a["tick"]
        limit = steps[i+1]["tick"] if i+1<len(steps) else q["sub_end"]-q["start"]
        new = a["state"]
        span = min(stage.get("motion",7), limit-t-1)
        if not any(state.get(k)!=new.get(k) for k in ("values","focus","through","gap")):
            span = 0
        points.append((t, span, state, new))
        state = new
    return points


def ticks(q):
    points = {a["tick"] for a in q.get("actions",[])}
    for t,n,_,_ in motion_points(q):
        points.update(range(t,t+n+1))
    return points


def state_at(q, tick):
    for start,n,old,new in reversed(motion_points(q)):
        if start<=tick:
            # 新标注从该格显示，色块和指示线从旧几何位置平滑过渡。
            p = min(1,(tick-start+1)/(n+1))
            return old, new, p*p*(3-2*p)
    return q["initial"], q["initial"], 1.


@lru_cache(maxsize=128)
def footer_box(design, expressions, hints):
    """算式左对齐，右边为本场景最长算式留够空间。"""
    min_hint = max((design.font(33).getlength(h) for h in hints), default=0)
    limit = 1620-min_hint if hints else RIGHT-LEFT
    require(limit>0,"底部文字过长，请缩短提示")
    size = min(design.fit(t, limit, 64, 36).size for t in expressions)
    width = max(design.font(size).getlength(t) for t in expressions)
    return size, width


def draw(design, p, q, tick):
    stage = q["stage"]
    prev, now, f = state_at(q,tick)
    focus, before = now.get("focus",0), prev.get("focus",0)
    labels = stage.get("labels",[])
    values = now.get("values",[None]*len(labels))
    old = prev.get("values",[None]*len(labels))
    def label(x,y,s,w,size,low,c=INK,anchor="lm",stroke=0):
        if s:
            design.label(p,(round(x),round(y)),str(s),round(w),size,low,c,anchor,stroke)
    def rect(x,y,r,b,color,rad=10,border=None,lw=1):
        if r>x and b>y:
            p.rounded_rectangle(tuple(round(v) for v in (x,y,r,b)),radius=max(0,min(rad,int((r-x)/2),int((b-y)/2))),
                                fill=color,outline=border,width=lw)
    title, note = stage.get("label",""),stage.get("note","")
    label(LEFT,343,title,740 if note else 1676,47,32,TEAL,"lm",1)
    label(RIGHT,343,note,900 if title else 1676,37,28,MUTED,"rm")
    hint, math = now.get("hint",""),now.get("math","")
    p.line((LEFT,710,RIGHT,710),fill="#B6C9BF",width=2)
    if math:
        box = stage.get("footer", {})
        size, width = footer_box(design, tuple(box.get("math", [math])), tuple(box.get("hint", [hint] if hint else [])))
        label(RIGHT-width,776,math,width+1,size,size,TEAL,"lm",1)
        available=1620-width
    else:
        available=1676
    label(LEFT,775,hint,available,47,32,INK,"lm",1)

    if stage["kind"]=="bars":
        left,right=394,1486
        cells=stage.get("cells",0)
        gap=4 if cells else 0
        def coord(v):
            return left+(right-left)*v/stage["max"]
        for i,name in enumerate(labels):
            y=545+(2*i+1-len(labels))*(51 if len(labels)==3 else 66)
            h=33 if len(labels)==3 else 43
            c=(BLUE,TEAL,RUST)[i]
            label(LEFT,y,name,250,47,30,c if focus==i+1 else INK,"lm",1)
            rect(left,y-h,right,y+h,GHOST)
            v=values[i]
            if v is not None:
                end=coord((old[i] or 0)*(1-f)+v*f)
                rect(left,y-h,end,y+h,c)
                label(RIGHT,y,f'{v} {stage["unit"]}',280,54,31,c,"rm",1)
            if i==1 and now.get("gap"):
                x=coord(v)
                r=coord(values[0])
                rect(x,y-h,r if prev.get("gap") else mix(x,r,f),y+h,AMBER)
            for k in range(1,cells):
                x=left+round((right-left)*k/cells)
                p.line((x,y-h,x,y+h),fill="#F6F4EB",width=gap+2)
            if focus==i+1 and v:
                rect(left-8,y-h-8,end+8,y+h+8,None,14,c,4)
        return
    if stage["kind"]=="grid":
        n,cols=stage["count"],stage["columns"]
        rows=(n+cols-1)//cols
        cw,ch=min(120,880/cols),min(106,286/rows)
        x0=LEFT+(880-cw*cols)/2
        y0=545-ch*rows/2
        def thresholds(v):
            return [v[0] or 0,v[1] or 0,(v[0] or 0) if v[2] is not None else 0]
        a,b=thresholds(old),thresholds(values)
        total,hit,to_read=[mix(u,v,f) for u,v in zip(a,b)]
        for i in range(n):
            x,y=x0+i%cols*cw,y0+i//cols*ch
            c=TEAL if i<hit else RUST if i<to_read else BLUE if i<total else GHOST
            rect(x+3,y+3,x+cw-3,y+ch-3,c,4)
            if c==RUST:
                cx,cy=round(x+cw/2),round(y+ch/2)
                half=max(3,round(min(cw,ch)*.16))
                for dx,dy in ((half,0),(0,half)):
                    p.line((cx-dx,cy-dy,cx+dx,cy+dy),fill="white",width=3)
        for i,(name,v,c) in enumerate(zip(labels,values,(BLUE,TEAL,RUST))):
            y=445+100*i
            if i+1==focus:
                rect(1052,y-43,RIGHT,y+43,"#E2E9E2",11)
            rect(1077,y-14,1105,y+14,c if v is not None else GHOST,4)
            label(1133,y,name,414,43,31,INK)
            label(1770,y,"?" if v is None else str(v),195,53,34,c if v is not None else MUTED,"rm",1)
        return
    if stage["kind"]=="flow":
        count=len(labels)
        sep=84
        w=(1672-sep*(count-1))/count
        centers=[]
        for i,name in enumerate(labels):
            x=LEFT+2+i*(w+sep)
            cx=x+w/2
            centers.append(cx)
            active=focus==i+1
            rect(x,438,x+w,649,TEAL if active else "#E2EAE2",17)
            label(cx,498,name,w-32,48,30,"white" if active else INK,"mm",1)
            label(cx,587,values[i] or "…",w-32,42,28,"#DBFFF0" if active else MUTED,"mm")
            if i:
                x1,x2=round(x-sep+14),round(x-14)
                p.line((x1,545,x2-9,545),fill=MUTED,width=5)
                p.polygon([(x2,545),(x2-17,533),(x2-17,557)],fill=MUTED)
        if focus:
            x=centers[focus-1]
            if before:
                x=mix(centers[before-1],x,f)
            rect(x-42,670,x+42,681,RUST,5)
        return
    # 预先测量完整公式，揭示新项时已显示的符号不重新居中。
    terms=stage["terms"]
    spacing=19
    size=design.fit("".join(terms),1638-spacing*(len(terms)-1),90,41).size
    widths=[design.font(size).getlength(s) for s in terms]
    x=960-(sum(widths)+spacing*(len(terms)-1))/2
    bounds=[]
    for i,(s,w) in enumerate(zip(terms,widths)):
        bounds.append((x,x+w))
        if i<now.get("through",0):
            label(x+w/2,535,s,w+2,size,size,TEAL if i+1==focus else INK,"mm",1)
        x+=w+spacing
    if focus:
        a,b=bounds[focus-1]
        u,v=bounds[before-1] if before else ((a+b)/2,)*2
        rect(mix(u,a,f),621,mix(v,b,f),633,RUST,5)
