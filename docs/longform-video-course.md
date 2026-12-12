# 长视频精读课制作与审校

[下载单独的技能包](https://raw.githubusercontent.com/wsh-dot/codex-skills/main/downloads/longform-video-course.zip) · [浏览源码](../skills/longform-video-course) · [阅读实战复盘](../skills/longform-video-course/references/casebook.md)

把一份技术报告讲到学习者能复述、验算和迁移。每条关键结论都能从视频时间码查回原文，每次重录都能核对改动前后的句子和时长。

![同一算例的两个镜头。左图固定工作量对比八秒和两秒，右图固定时间对比一份和四份。](assets/longform-video-course-preview.jpg)

这两个镜头取自自拟算例。每份报表由 8 秒缩短到 2 秒，耗时下降 75%。若任务连续执行且中间无需等待，8 秒内能做的报表就从 1 份变为 4 份。视频中的两幅图各自固定一个条件，供学习者辨认分母。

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

本版 ZIP 的 SHA-256 为 `08bbf327f6a562b790f2575d44935b02db0131b0feeaec9ee2bdb7fe4d9abfa0`。Windows 可用 `Get-FileHash ./longform-video-course.zip` 核对。安装后在新会话里输入 `$longform-video-course`。

## 从实际任务开始

**制作新课**

```text
请用 $longform-video-course 把附件里的论文做成中文精读课。
我能读基础公式，但没有学过这篇论文里的方法。
先把一个难点做成完整小样，自检通过后继续制作全课。
每章放一个能亲手算的例子。交付带章节的 MP4、SRT、离线学习页和原文覆盖表。
```

**修正读音，保持内容**

```text
请用 $longform-video-course 检查这版视频的术语和数字。
保留全部章节与原句 ID，只重录需要修正的地方。
回听新录音前后的过渡，给我新旧时间对照和时长变化原因。
```

**只做审校**

```text
请用 $longform-video-course 对照报告与成片检查漏讲和错误推论。
列出时间码、PDF 物理页、证据和改法。把实际回听与自动检测分开统计。
这次只给我审校结果，保留现有视频。
```

## 运行条件

- 技能的阅读、教学设计和复核流程可与现有编辑工具一起用。脚本提供本地参考实现。制作时需要编写讲稿、安排画面并准备声源。
- 只检查示例清单需要 Python 3.10 或更新版本。进入技能目录后运行 `python -B -X utf8 scripts/course.py check assets/example.json`。这个自拟算例未绑定 PDF，预计显示 2 章、5 句、4 条依据。
- 建档、渲染和验收使用 PyMuPDF、PyAV、NumPy、Pillow、fontTools、FFmpeg 及能显示所需字形的字体。在项目虚拟环境中可按需安装 `python -m pip install PyMuPDF "av>=16" numpy Pillow fonttools`。另外准备 FFmpeg 可执行文件，必要时用 `--ffmpeg` 和 `--font` 指定路径。
- 已有逐句 WAV 时可跳过合成。可选普通话适配器使用本地 Kokoro 多语模型、onnxruntime 和 pypinyin。可选转写使用 faster-whisper 和本地识别模型。ZIP 不含模型、字体、原报告和真实课程音视频。
- 从 Git 克隆了整个仓库的读者，还可在仓库根目录执行 `python -B -X utf8 tests/longform-video-course/test_workflow.py`。只用标准库即可测试计时、覆盖、重录和漏句检查。加上 `--media` 会用临时测试音和示例生成视频，并核验解码结果。

## 验收时看哪些证据

| 关心的问题 | 重点查看 |
|---|---|
| 是否覆盖原文重点 | `coverage.csv` 的命题去向和时间码、`coverage-changes.csv` 的版本变化，回到原文与成片复核 |
| 为什么片长变了 | `duration.csv` 的逐章时长分解、`changes.csv` 的新增、移除、改写、录音与移位 |
| 听起来是否准确 | 从最终成片导出的片段、`listen.html` 的盲听记录及数字、多音字、停顿核对 |
| 有没有错位或串音 | `report.json` 的实测时长、章节数、逐句音频对位与适用版式下的字幕字形对照 |

这套工具曾用于复核一门 12 章、225 个场景、1,196 句的近两小时中文课程。将音频与原 WAV 比对能发现错位，发音与语义仍需回听。仅有 MP4 和 SRT 时会收窄技术检查范围，不能据此声称已核对整篇原文。

[教学设计](../skills/longform-video-course/references/authoring.md) · [口播检查](../skills/longform-video-course/references/voice.md) · [完整命令与清单格式](../skills/longform-video-course/references/tools.md) · [交付验收](../skills/longform-video-course/references/delivery.md)
