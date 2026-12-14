# 长视频精读课制作与审校

[下载单独的技能包](https://raw.githubusercontent.com/wsh-dot/codex-skills/main/downloads/longform-video-course.zip) · [浏览源码](../skills/longform-video-course) · [阅读实战复盘](../skills/longform-video-course/references/casebook.md)

把一份技术报告讲到学习者能复述、验算和迁移。每条关键结论都能从视频时间码查回原文，每次重录都能核对改动前后的句子和时长。

![同一算例的两个镜头。左图固定工作量对比八秒和两秒，右图固定时间对比一份和四份。](assets/longform-video-course-preview.jpg)

这两个镜头取自自拟算例。每份报表由 8 秒缩短到 2 秒，耗时下降 75%。若任务连续执行且中间无需等待，8 秒内能做的报表就从 1 份变为 4 份。视频中的两幅图各自固定一个条件，供学习者辨认分母。

## 看一次完整的推导

![自测后先高亮分母，再补出耗时降幅。等式左侧保持原位，字幕同时揭示答案。](assets/longform-video-course-steps.gif)

这段无声动图截自通用样课。先问“应该除以几秒”，再指向原用时，最后补上 75%。把同一个意群保留为一段录音，避免为了切动画念成一串单字。

- **同步关键词。** 对照真实 WAV 标出词首。可以手工标记，或用本地识别模型给出候选并回听校正。改过录音或关键文字，旧表会失效。
- **连续推导。** 条形图展示差值，网格表示命中和缺失，流程图追踪同一份输入，公式逐项展开。图示、硬字幕、SRT 和离线学习页使用同一张时间表。初学模式下，自测答案随讲解出现，回拖后重新隐藏。
- **先试最难的一段。** 用 `pilot.py build` 按场景生成样片和 `pilot.html`。静音检查推导，遮屏回听后看同步，最后模拟 390 像素宽度检查单位与字幕。结论可导出并绑定当前视频与时间轴。技术检查不会替人勾选通过。

打开 [分步样课](../skills/longform-video-course/assets/animated.example.json) 和 [完整命令、清单格式与验收流程](../skills/longform-video-course/references/animation.md)。样课使用教学假设，可先试 `input` 场景。已有的整句课稿仍可使用。

## 安装

只安装 [skills/longform-video-course](https://github.com/wsh-dot/codex-skills/tree/main/skills/longform-video-course)。可以把下面的文字交给支持 GitHub 子目录安装的助手。

```text
请从 https://github.com/wsh-dot/codex-skills/tree/main/skills/longform-video-course 安装技能。
保留 SKILL.md、agents、assets、references、scripts。若本机有同名改动，先保留旧版。
```

也可以下载 ZIP。包内最外层已经是 `longform-video-course`，将这个文件夹放到 Codex 的用户技能目录，检查 `longform-video-course/SKILL.md` 是否直接可见。其他支持 `SKILL.md` 的工具请使用各自的技能目录。

**Windows PowerShell**，在下载目录执行。

```powershell
$base = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
$skills = Join-Path $base 'skills'
if (Test-Path -LiteralPath (Join-Path $skills 'longform-video-course')) { throw '请先保留现有同名技能' }
Expand-Archive -LiteralPath './longform-video-course.zip' -DestinationPath $skills
```

**macOS 或 Linux**，在下载目录执行。

```sh
base="${CODEX_HOME:-$HOME/.codex}"
mkdir -p "$base/skills"
if [ -e "$base/skills/longform-video-course" ]; then
  echo "请先保留现有同名技能"
else
  unzip longform-video-course.zip -d "$base/skills"
fi
```

本版 ZIP 的 SHA-256 为 `d71cbc39cdbb81e363ce153cd2af9930b1a0717bec28d51f6dde3ae2d785e994`。Windows 可用 `Get-FileHash ./longform-video-course.zip` 核对。安装后在新会话里输入 `$longform-video-course`。

## 从实际任务开始

**制作新课**

```text
请用 $longform-video-course 把附件里的论文做成中文精读课。
我能读基础公式，但没有学过这篇论文里的方法。
先把一个难点做成完整小样，自检通过后继续制作全课。
样片优先选推导最难的一段。让图示和字幕跟随实际口播，先静音看图，再回听同步，最后看窄屏。
每章放一个能亲手算的例子。交付带章节的 MP4、SRT、离线学习页和原文覆盖表。
```

**修正读音，保持内容**

```text
请用 $longform-video-course 检查这版视频的术语和数字。
保留全部章节与原句 ID，只重录需要修正的地方。
回听新录音前后的过渡，给我新旧时间对照和时长变化原因。
```

**手机上字幕或画面先跳到下一句**

```text
请用 $longform-video-course 排查这支 MP4。手机相册直接播放时，
约 15 秒处声音还在讲条件，画面和字幕已经到了下一个问题。
保留原件，先核对音轨、真实显示帧和句内触发点，再看连续播放和回拖。
把文件检查、浏览器抽测和手机实测分开记录。
```

在技能文件夹中可直接运行下列命令，改用自己的原片和出现问题的秒数。报告目录应当尚不存在。

```shell
python -B -X utf8 scripts/mobile.py course.mp4 mobile-check --at 15
```

只扫包需 PyAV 16。可加 `--browser` 和本机 Chrome 或 Edge 可执行文件路径，离线检查横竖屏、倍速和跨章。另需 Python 的 Playwright、NumPy 和 Pillow。文件核验及浏览器抽测各有边界，手机实测另填 `device.csv`。查看 [问题分流、修复与验收细则](../skills/longform-video-course/references/mobile.md)。

**只做审校**

```text
请用 $longform-video-course 对照报告与成片检查漏讲和错误推论。
列出时间码、PDF 物理页、证据和改法。把实际回听与自动检测分开统计。
这次只给我审校结果，保留现有视频。
```

## 运行条件

- 技能的阅读、教学设计和复核流程可与现有编辑工具一起用。脚本提供本地参考实现。制作时需要编写讲稿、安排画面并准备声源。
- 只检查示例清单需要 Python 3.10 或更新版本。进入技能目录后运行 `python -B -X utf8 scripts/course.py check assets/example.json`。整句算例为 2 章、5 句、4 条依据。改用 `assets/animated.example.json` 检查分步版，预计显示 2 章、5 句、7 条依据。两个教学算例均未绑定 PDF。
- 建档、渲染和验收使用 PyMuPDF、PyAV、NumPy、Pillow、fontTools、FFmpeg 及能显示所需字形的字体。在项目虚拟环境中可按需安装 `python -m pip install PyMuPDF "av>=16" numpy Pillow fonttools`。另外准备 FFmpeg 可执行文件，必要时用 `--ffmpeg` 和 `--font` 指定路径。
- 已有逐句 WAV 时可跳过合成。可选普通话适配器使用本地 Kokoro 多语模型、onnxruntime 和 pypinyin。可选转写使用 faster-whisper 和本地识别模型。ZIP 不含模型、字体、原报告和真实课程音视频。
- 从 Git 克隆了整个仓库的读者，还可在仓库根目录执行 `python -B -X utf8 tests/longform-video-course/test_workflow.py`。只用标准库即可测试计时、覆盖、重录和漏句检查。同一目录下的 `test_animation.py` 检查关键词、同帧冲突、旧录音误用和自测答案的显示时机。`test_mobile.py` 验证停留帧距、时钟和跳转，在媒体测试中故意加入时长相同的稀疏帧、错误主图、错误字幕和延迟声音。三套测试均可加 `--media` 实际生成视频并解码。新版还检查追加答案前后的等式位置、章节缓存及验收记录绑定。

## 验收时看哪些证据

| 关心的问题 | 重点查看 |
|---|---|
| 是否覆盖原文重点 | `coverage.csv` 的命题去向和时间码、`coverage-changes.csv` 的版本变化，回到原文与成片复核 |
| 为什么片长变了 | `duration.csv` 的逐章时长分解、`changes.csv` 的新增、移除、改写、录音与移位 |
| 听起来是否准确 | 从最终成片导出的片段、`listen.html` 的盲听记录及数字、多音字、停顿核对 |
| 结果是否提前出现 | `steps.csv` 中的词首、时间码和字幕，对照样片与学习页的暂停、搜索和回拖 |
| 是否已经看过样片 | `pilot.html` 导出的静音、带声、窄屏记录，可用 `pilot.py review` 校验对应版本和待改项 |
| 字幕何时跟上口播 | `verify.py --sync` 结合时间轴和逐句 WAV 生成 `sync.csv`，标出估计起声点、波形偏移和待复听项 |
| 手机直放是否提前 | `mobile.json` 的实测最大帧跨度、浏览器实播与跳转结果，`callbacks.csv` 的时钟记录，以及在目标设备上填写的 `device.csv` |
| 有没有错位或串音 | `report.json` 的实测时长、章节数、逐句音频对位与适用版式下的字幕字形对照 |

这套工具曾用于复核一门 12 章、225 个场景、1,196 句的近两小时中文课程。将音频与原 WAV 比对能发现错位，发音与语义仍需回听。仅有 MP4 和 SRT 时会收窄技术检查范围，不能据此声称已核对整篇原文。

[教学设计](../skills/longform-video-course/references/authoring.md) · [口播检查](../skills/longform-video-course/references/voice.md) · [完整命令与清单格式](../skills/longform-video-course/references/tools.md) · [交付验收](../skills/longform-video-course/references/delivery.md)
