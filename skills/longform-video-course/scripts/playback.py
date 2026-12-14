"""可选实播。直接打开本机 MP4，记录浏览器帧回调，回拖后对照上下两个区域的像素。"""
from io import BytesIO
import math
from urllib.parse import unquote

from course import FPS, require, tab

# 使用播放器的媒体时钟。输出静音，音轨参与播放，不能由此得出扬声器或蓝牙延迟。
PLAY = """async (v,[start,stop,rate])=>{
  v.pause(); v.playbackRate=rate;
  const wait=async(t)=>{
    const limit=performance.now()+10000;
    while(!t()){
      if(v.error||performance.now()>limit) throw Error('媒体加载或定位失败');
      await new Promise(r=>setTimeout(r,15));
    }
  };
  v.currentTime=start;
  await wait(()=>!v.seeking && v.readyState>=2);
  const log=[], stalls=[], before=v.getVideoPlaybackQuality().droppedVideoFrames;
  let id;
  const frame=(time,meta)=>{
    if(!v.seeking) log.push([v.currentTime,meta.mediaTime,meta.presentedFrames]);
    id=v.requestVideoFrameCallback(frame);
  };
  const stall=()=>stalls.push(v.currentTime);
  v.addEventListener('waiting',stall);
  id=v.requestVideoFrameCallback(frame);
  const end=stop>=v.duration-.002, since=performance.now();
  try {
    await Promise.race([v.play(),new Promise((_,reject)=>setTimeout(()=>reject(Error('无法开始播放')),10000))]);
    const timeout=10000+2000*(stop-start)/rate;
    while(!v.ended && (end || v.currentTime<stop) && !v.error && performance.now()-since<timeout)
      await new Promise(r=>setTimeout(r,12));
    return {log,stalls,end:v.currentTime,ended:v.ended,error:v.error?.code||0,
            dropped:v.getVideoPlaybackQuality().droppedVideoFrames-before};
  } finally {
    v.cancelVideoFrameCallback(id); v.removeEventListener('waiting',stall); v.pause();
  }
}"""

SEEK = """async (v,t)=>{
  v.pause(); v.playbackRate=1; v.currentTime=t;
  const until=performance.now()+10000;
  while(v.seeking||v.readyState<2){
    if(v.error||performance.now()>until) throw Error('拖动后没有画面');
    await new Promise(r=>setTimeout(r,15));
  }
  await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
  const b=v.getBoundingClientRect(), s=Math.min(b.width/v.videoWidth,b.height/v.videoHeight);
  return [v.currentTime,innerWidth,b.x+b.width/2,b.y+b.height/2,s*v.videoWidth,s*v.videoHeight];
}"""


def windows(duration, chapters, points):
    def around(t, before, after, rate):
        return max(0, t-before), min(duration, t+after), rate, t
    yield 0, min(duration, 25), 1, None
    yield around(duration/2, 2, 3, 1.5)
    for i, c in enumerate(chapters):
        if 0 < c < duration:
            yield around(c, 1.5, 4.5, (1, 1.5, 2)[i%3])
    for t in points:
        yield around(t, 3, 3, 1)
    yield max(0, duration-7), duration, 2, None


def measure(result, start, stop, speed, center, duration):
    # 只略过定位后首 100 毫秒，用于区分 seek 前的旧回调与持续播放。
    samples = [(t,m) for t,m,_ in result["log"] if t >= start+.1]
    issues = []
    if result["error"] or result["end"] < stop-.05 or (stop >= duration-.002 and not result["ended"]):
        issues.append("未播到指定终点")
    stats = dict(start=start, stop=stop, speed=speed, center=center, actual_end=result["end"],
                 ended=result["ended"], samples=len(samples), dropped=result["dropped"],
                 stalls=result["stalls"], issues=issues)
    if not samples:
        issues.append("缺少连续播放的帧回调")
        return stats
    diff = [m-t for t,m in samples]
    times = [start] + [t for t,_ in samples] + [result["end"]]
    worst = max(range(len(diff)), key=lambda i: abs(diff[i]))
    stats.update(lead_s=round(max(0.,max(diff)),6), lag_s=round(max(0.,-min(diff)),6),
                 largest_gap_s=round(max(b-a for a,b in zip(times,times[1:])),6),
                 worst_clock_and_frame_s=samples[worst])
    if stats["lead_s"] > .2 or stats["lag_s"] > .2 or stats["largest_gap_s"] > .5:
        issues.append("画面时钟偏离超过 200 毫秒，或帧回调空档超过半秒")
    if any(x[1] >= y[1] for x,y in zip(samples,samples[1:])):
        issues.append("帧回调的媒体时间未递增")
    if center and center-start>.5 and stop-center>.5 and not (samples[0][1] < center < samples[-1][1]):
        issues.append("未取得目标时刻前后的显示帧")
    return stats


def reference(src, stream, pos):
    src.seek(int(pos / stream.time_base), stream=stream, backward=True)
    last = None
    for frame in src.decode(stream):
        require(not frame.is_corrupt and frame.pts is not None, "跳转处解码失败")
        if float(frame.pts*frame.time_base) > pos:
            break
        last = frame
    require(last is not None, "跳转处没有可比对的帧")
    return last.to_image(), float(last.pts*last.time_base)


def compare(png, rect, ref):
    """用 contain 后的实际片区比对，给不同缩放内核留出两像素边界。"""
    import numpy as np
    from PIL import Image
    screen = Image.open(BytesIO(png)).convert("L")
    _, vw, cx, cy, width, height = rect
    scale = screen.width/vw
    box = tuple(round(k*scale) for k in (cx-width/2, cy-height/2, cx+width/2, cy+height/2))
    shot = screen.crop(box)
    w, h = shot.size
    require(w >= 100 and h >= 80, "浏览器视频区域过小")
    actual = np.asarray(shot, dtype="float32")
    target = np.asarray(ref.convert("L").resize((w,h), Image.Resampling.BILINEAR), dtype="float32")

    def region(a,b):
        y,z = round(h*a)+2, round(h*b)-2
        sample = target[y:z, 2:-2]
        # 平坦的清屏或纯色区没有可用的相关系数，改用绝对亮度差。
        sigma = sample.std()
        best = -1.
        for dy in range(-2,3):
            for dx in range(-2,3):
                found = actual[y+dy:z+dy, 2+dx:w-2+dx]
                if sigma < 3 or found.std() < 3:
                    score = 1 - float(np.abs(sample-found).mean())/32
                else:
                    score = float(((sample-sample.mean())*(found-found.mean())).mean()/(sigma*found.std()))
                best = max(score, best)
        return round(best,4)

    return region(0, .81), region(.81, 1)


def exercise(movie, executable, report, points, out):
    import av
    from playwright.sync_api import sync_playwright
    require(executable.is_file(), "请提供本机浏览器可执行文件")
    duration, chapters = report["video_seconds"], report["chapter_starts_s"]
    require(duration >= .6, "片段过短，无法进行连续播放抽测")
    errors, runs, seeks, retries = [], [], [], []
    rows = [["片段", "倍速", "播放时钟秒", "显示帧秒", "累计呈现帧"]]
    targets = [duration/2, min(2.8, duration/4), duration-.02, *points]
    targets += [min(duration-.02,t+2.8) for t in reversed(chapters) if t > 0]
    # 取目标格中间以避开恰好位于边界的取整差异。
    positions = list(dict.fromkeys(min(duration-.001, (math.floor(t*FPS)+.5)/FPS) for t in targets))
    with av.open(str(movie)) as src, sync_playwright() as pw:
        stream = src.streams.video[0]
        stream.codec_context.thread_count = 2
        app = pw.chromium.launch(executable_path=str(executable.resolve()), headless=True,
                args=["--disable-background-networking","--disable-sync","--mute-audio",
                      "--no-first-run","--autoplay-policy=no-user-gesture-required"])
        version = app.version
        for w,h,dpr in [(844,390,1),(390,844,2)]:
            dim = dict(width=w,height=h)
            ctx = app.new_context(offline=True, viewport=dim, screen=dim, has_touch=True,
                                  is_mobile=True, device_scale_factor=dpr)
            page = ctx.new_page()
            page.set_default_timeout(20000)
            page.on("pageerror", lambda err: errors.append(str(err)[:200]))
            page.goto(movie.as_uri(), wait_until="commit")
            page.wait_for_function("()=>document.querySelector('video')?.readyState>=1")
            v = page.locator("video").first
            url, length, supported = v.evaluate("""v=>{
                v.pause(); v.controls=false; v.playsInline=true; v.muted=false;
                return [v.currentSrc,v.duration,!!v.requestVideoFrameCallback];
            }""")
            require(unquote(url)==unquote(movie.as_uri()) and abs(length-duration)<.05 and supported,
                    "未直接打开目标 MP4、时长不符或浏览器不支持帧回调")
            if w > h:
                for start,stop,speed,center in windows(duration,chapters,points):
                    for attempt in (1, 2):
                        result = v.evaluate(PLAY,[start,stop,speed])
                        run = measure(result,start,stop,speed,center,duration)
                        runs.append(dict(run,attempt=attempt))
                        rows.extend([[len(runs),speed,*row] for row in result["log"]])
                        # 时间错位、解码异常等始终记为失败。偶发等待和丢帧保留首测并原速复测。
                        errors.extend(f"实播 {start:.3f}s ×{speed}，{e}" for e in run["issues"])
                        if not (run["dropped"] or run["stalls"]):
                            break
                        if attempt == 1:
                            retries.append(len(runs))
                        else:
                            errors.append(f"实播 {start:.3f}s ×{speed}，复测仍有掉帧或等待，需排查")
            for i,pos in enumerate(positions):
                ref, frame_time = reference(src, stream, pos)
                rect = v.evaluate(SEEK, pos)
                png = page.screenshot()
                filename = f"seek-{w}-{i+1:03}.png"
                (out / filename).write_bytes(png)
                board, caption = compare(png, rect, ref)
                seeks.append(dict(width=w, target=pos, clock=rect[0], frame=frame_time,
                                  upper=board, lower=caption, screenshot=filename))
                if abs(rect[0]-pos)>.01 or board<.85 or caption<.85:
                    errors.append(f"跳转后需核对播放器与解码画面，{filename}，{pos:.3f} 秒")
            ctx.close()
        app.close()
    tab(out/"callbacks.csv",rows)
    return dict(version=version, runs=runs, seeks=seeks, errors=errors, retried_runs=retries,
                limits="桌面浏览器直接播放本地 MP4，横屏测时，横竖屏跳转并对图，未测试真机和音响。")
