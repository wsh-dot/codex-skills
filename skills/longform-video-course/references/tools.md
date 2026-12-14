# 本地工具与清单格式

用已有工具链时可以只调用其中一个阶段。下面的例子采用 PowerShell，在工作目录执行。目录名和中文文件名都可更改。每次使用新的索引文件名、时间轴目录、成片目录和检验目录。缓存可跨版本共用。所有脚本均在本机运行，不负责下载模型、向外发送材料或代替原文阅读。

需要在一句录音中同步公式、图形、字幕或试制部分场景时，准备逐句录音后转到 [关键词同步与样片验收](animation.md)。旧清单仍使用原命令和整句字幕。

## 1. 确定环境

以技能安装目录为 `$S`。解压试用时将它指向实际的 `longform-video-course` 文件夹。Python 3.10 以上，Windows 推荐 `-B -X utf8`。先检查本机已有环境，只为所需阶段补依赖，优先使用项目隔离环境。

```powershell
$homeDir = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
$S = Join-Path $homeDir 'skills/longform-video-course'
python -B -X utf8 "$S/scripts/course.py" --help
```

| 环节 | 依赖 |
|---|---|
| 普通 JSON 清单检查、已有 WAV 计时 | Python 标准库。绑定 PDF 时加 PyMuPDF。 |
| 原文建档与页图 | PyMuPDF，可导入 `fitz`。扫描件需另做 OCR。 |
| 本地普通话合成，可选 | NumPy、onnxruntime、pypinyin 和兼容的离线模型。直接用逐句录音时可跳过。 |
| 渲染 | 带 libx264 的 PyAV、Pillow、fontTools、中文字体和能编码 AAC 的 FFmpeg。 |
| 成片检验 | PyAV 16 或具备 `chapters()` 接口的兼容版本、NumPy 和 FFmpeg。抽帧、硬字幕检查加 Pillow，硬字幕检查还需原字体和 fontTools。 |
| 关键词时间表、样片 | 手工填时间只需标准库。自动定位需 faster-whisper 和本地识别模型。样片还需渲染和成片检验依赖。 |
| 手机交付检查 | `mobile.py` 扫包用 PyAV 16。加 `--browser` 时另需 Playwright 的 Python 包、Pillow、NumPy 和本机支持 H.264 的 Chrome 或 Edge。 |
| 听校页 | 基础版只需 Python 标准库，自动转写另需 faster-whisper 及本地模型。 |

这里实测过 Python 3.12、PyMuPDF 1.26、PyAV 16、Pillow 10、NumPy 1.26、fontTools 4、ONNX Runtime 1.20、pypinyin 0.55 和 faster-whisper 1.2。这些是测试组合，可以使用其他兼容版本。

渲染和验收优先读取 `--ffmpeg`、环境变量 `FFMPEG_EXE`、系统可执行文件，再尝试已有的 `imageio_ffmpeg`。Windows 若只有 `ffmpeg.cmd` 包装，指定真实 `ffmpeg.exe` 的完整路径。字体可用 `--font` 指定实际字体文件，默认查找微软雅黑、苹方、Noto CJK 的常见安装位置。中文字体缺数学符号时，先重画公式图或改用覆盖完整的字体。

使用便携版 FFmpeg 时，将 `$env:FFMPEG_EXE` 指向已核实的可执行文件，用 `& $env:FFMPEG_EXE -version` 验证。若当前 Python 环境已安装 `imageio-ffmpeg`，也可用 `python -c "import imageio_ffmpeg as f; print(f.get_ffmpeg_exe())"` 定位。命令行能找到同名批处理文件时，仍要检查它指向的程序是否存在。

## 2. 只有旧片，先检查

若反馈手机播放错位，先看 [手机直放排查与验收](mobile.md)。用 `mobile.py` 扫包，保存旧片结果。再用下面的命令解码。旧片不符合本工具的手机交付规格时，`verify.py` 会给出 `mobile_issues` 提示，加 `--mobile` 可要求严格通过。

```powershell
python -B -X utf8 "$S/scripts/verify.py" "原版.mp4" "旧片技术检查" --srt "旧字幕.srt" --shots --clips 1 3
python -B -X utf8 "$S/scripts/listen.py" "旧片技术检查"
```

如果没有 SRT，去掉 `--srt` 和 `--clips`。无时间轴时，工具能做解码、音画时长、字幕时间和音量检查。`--shots` 有字幕时每条取样一次，没有字幕时按分钟取样。`--clips` 后的数字是字幕序号。先查看抽帧和听辨，再判断是否需要从原音转写并校时。不要声称已逐句匹配原稿或比过硬字幕。

## 3. 新课从原文开始

```powershell
python -B -X utf8 "$S/scripts/course.py" inventory "报告.pdf" "原文"
```

将生成 `source.json`、`pages.csv` 和按物理页编号的文本与 PNG。`--images 1,3-5` 只渲染选定图页，`--images none` 只取文本。两种情况仍逐页提取所有文本。图表候选仅便于定位，可能包含正文交叉引用。核对页图后再填写每页去向，尤其检查图注、页脚、小字、负号与附录。

以 [example.json](../assets/example.json) 为可运行的课堂算例。下段是小样演练。制作真实课程时重新写清单中的命题、章节和镜头，不把示例算例当成原文。

```powershell
Copy-Item -LiteralPath "$S/assets/example.json" -Destination "样课.json"
python -B -X utf8 "$S/scripts/course.py" check "样课.json"
```

### 清单约定

- `version` 取 1。`title` 为课程名。只有用户指定时长时才设 `minutes`，单位分钟，例如 `[90,120]`。`check` 验结构，`plan` 按实长检查。
- PDF 项目将 `source.json` 对象作为清单顶层的 `source`，包括 `file`、`sha256`、`pages` 和 `excluded`。若清单与 `source.json` 不同目录，须将 `file` 改为相对清单的路径。直接在建档目录保存 `课程.json` 可以沿用原路径。`excluded` 每项含 `pages` 整数数组与 `reason`，例如 `{"pages":[2,3,4],"reason":"目录，仅用于导航"}`。未绑定 PDF 时只能验证清单内部引用。
- `evidence` 各项有 `id`、`label`、`point`、`limit`、`mode`。PDF 的每项还需要 `pages` 物理页数组，`label` 只写节名、图号或表名。学习页会自动添加页码。`teach` 要有口头解释，`show` 仅展示，二者都要被真实的句子引用。`companion` 放入课后材料，`omit` 略去，两者填 `reason`。脚本只能检查关联关系，讲到什么程度还得回听、看图。
- `chapters → scenes → cues` 依次组织章、场景与意群。每层均有稳定且全局唯一的 `id`，以英文字母或数字开头，可含 `-_.`。章和场景要有 `title`。章首 `intro` 默认 48 格，场景的 `tag` 可标物理页、图号或课堂假设。
- 每句必填 `caption` 和 `refs`。`refs` 是命题 ID 数组。`spoken` 省略时沿用字幕。需要区分数字、字母、数学符号时主动改写。`wav` 是已有单句录音路径，优先于自动合成。`speed` 覆盖单句合成速度。
- 单句可选 `pinyin`，写成空格分开的完整拼音序列，每个汉字一个音节，不含标点，轻声用 5，ü 用 v。例如口播“请看图一。”可写 `"qing3 kan4 tu2 yi1"`。它比词组表优先。中文合成器要求 `spoken` 使用汉字与常规标点，特殊英文读法可用外部录音。
- 文字画面用 `heading` 和可选 `detail`。简单比较可加 `bars`，见样课。`max` 为共同量程，`unit` 给单位，每组 `rows` 最多三项，数值从零起且不超过量程。坐标复杂或需要负值时用自绘图。
- 自定义画面用 `frames` 替代 `heading/detail/bars`。例如 `[{"tick":0,"image":"图/空白网格.png"},{"tick":18,"image":"图/选中两块.png"}]`。第一帧从句子画面起点 0 开始，后续点严格增加且小于本句字幕时长，单位为 1/24 秒。原图等比放入 1676 × 532 的区域，外框自带场景标题与字幕。帧数按推理步骤决定，不必为长停留生成重复图。
- 句子可用 `onset_ms` 标记首个音节在 WAV 中的位置，单位为毫秒。需填写同句 `timing_sha256`，其余动作时间也在该句手工填写。见 [手机同步与首字入场](mobile.md)。
- 普通停顿 `pause` 是额外时钟格。若设 `"quiz": true`，预留足够思考和暂停时间，至少 12 格。答案放在同章下一句，避免预先写进题页、题干或前句依据。
- `retired` 是待删旧句 ID 到具体理由的对象。先核实删除是本次任务允许的，再填理由。传了 `--baseline` 时少一个旧 ID 或理由对不上都会报错。纯校音保留整个旧句集合。

## 4. 录音、计划、渲染与验收

**外部音频路径。** 每个意群在清单中写 `wav`，文件统一为单声道 24 kHz、16 位无压缩 PCM WAV。直接运行下方的 `plan`，去掉 `--voices`。原始录音保留，先在工程下建好 `配音` 目录，转换到新文件。单条示意命令如下。

```powershell
& $env:FFMPEG_EXE -n -i "原录音.wav" -ac 1 -ar 24000 -c:a pcm_s16le "配音/q01.wav"
```

**可选离线普通话合成路径。** 只使用受信任且有使用权的模型。`$model` 指向本地 Kokoro int8 multi-lang v1.1 的文件夹。它应含 `model.int8.onnx`、`voices.bin`、`tokens.txt`、`lexicon-zh.txt`，声线张量布局为每人 510 × 256，模型输入名为 `tokens/style/speed`。曾用过该格式的工程可先检查工程下的 `dubbing/kokoro-int8-multi-lang-v1_1`、项目虚拟环境或已有的 `tts_lib`。先确认环境里能导入依赖。不要把陌生附件目录加进 Python 搜索路径。

```powershell
$model = (Resolve-Path 'dubbing/kokoro-int8-multi-lang-v1_1').Path
$terms = Join-Path $S 'assets/terms.example.json'
python -B -X utf8 "$S/scripts/narrate.py" "样课.json" "发音预览.json" --model "$model" --terms "$terms" --preview
python -B -X utf8 "$S/scripts/narrate.py" "样课.json" "配音索引1.json" --model "$model" --terms "$terms" --cache "句子缓存"
```

先检查预览，再合成。默认声线 20、速度 1.04 仅为该适配器的小样参数。`--speaker` 和 `--speed` 可改。`--terms` 传经核对的项目词组表。`--lexicon` 可传“无调拼音 → 模型音素符号”的补充 JSON。`--preview` 只检查读音，不代表模型会按预期发声。合成时会跳过带 `wav` 的句子。修改口播、词典、速度、音素或声线后，生成新的索引，复用同一缓存，不编辑旧索引。

**从音频排片。** 成片与校验都要用同一版计划。先检查计划目录的 `coverage.csv` 和 `review.csv`，确认时长、条件、镜头和读音，再渲染。

```powershell
python -B -X utf8 "$S/scripts/course.py" plan "样课.json" "计划1" --voices "配音索引1.json"
python -B -X utf8 "$S/scripts/render.py" "计划1" "成片1" --cache "章节缓存"
python -B -X utf8 "$S/scripts/verify.py" "成片1/course.mp4" "检验1" --timeline "计划1/timeline.json" --shots --clips "*"
python -B -X utf8 "$S/scripts/listen.py" "检验1"
```

- `计划1` 中的 `timeline.json` 是内部索引，`course.wav` 是全片连续母带。`course.srt` 与 `chapters.ffmeta` 来自同一时间轴。`duration.csv` 按章分开列出片头、录音、补零、其他间隔和总长，传入旧计划时还会列出净变化。不要手改生成物来修内容。
- `成片1` 的 `course.mp4`、`course.srt`、`study.html` 放在一起即可离线学习。`render.json` 是工程核验凭据。学习页使用 MP4 中的硬字幕，支持章节选择、讲稿检索、倍速、自测暂停、原文定位和课后材料。默认无需网络，也不复制 PDF。仅在有权随附原文且符合任务范围时给 `render.py` 添加 `--include-pdf`，会核对指纹、复制 `source.pdf` 并添加页码跳转。部分外部阅读器可能忽略 `#page=`，保留可手动回查的物理页。开启自测暂停时，课后材料在自测结束后显示。分步课还会等到讲至末句，开启复习全文可预览。
- `--step-shots` 会按每步结束前的画面取样，替代按场景取样。`hard_caption_cues` 是原句数，`hard_caption_states` 是字幕状态数，`checked_action_frames` 统计动作采样点。`checked_board_frames` 统计逐帧比对的主画面，包含静止和清屏段。在时间轴和渲染凭据齐备时应等于 `decoded_video_frames` 和计划格数。
- 加 `--sync` 时需提供 `--timeline` 和逐句 WAV。`sync.csv` 给出每段字幕的起声候选、估计偏移和回听提示。样片自动生成这份表。
- `检验1/report.json` 给出实测指标，`decoded.csv` 给出逐句音频指标。`--shots` 导出每个场景的一张实际采样图，合并成缩略图表并附位置索引。`--clips q01 q03` 只导出指定句，`--clips "*"` 会保存每句音频。两小时课程的整段 24 kHz PCM16 约 346 MB，另计原音、缓存、解码片段和图帧空间。
- `检验1/listen.html` 与 `clips` 目录配套。逐句听辨，可导出 JSON 记录。恢复要求同一成片指纹、同一片段集合和顺序。使用离线转写时可运行 `python -B -X utf8 "$S/scripts/listen.py" "检验1" --name "转写听校.html" --model "$asrModel"`，其中 `$asrModel` 为已就绪、含 `model.bin` 的 faster-whisper 中文或多语模型目录。转写读的是从成片导出的声音，默认不向识别器提供标准答案。
- 只有 `--timeline` 加上对应的单句 WAV、外置 SRT 才能比对原音与字幕。只有本渲染器生成的对应 `render.json`、相同字体和时间轴齐备时，才做硬字幕字形比对。报告为 0 的检查不要说做过。`.95` 波形相关系数和 `.94` 字形重合分数是该流程的排查阈值，不是语言和教学质量评分。背景音乐、母带处理、字体变化、外部版式需要专门的复核方式。
- 旧工程如已有整数时间表，可以在独立目录生成兼容的 `timeline.json`。保留 `fps=24`、`rate=24000`、`ticks`、章节数组 `id/title/start/end` 与句子数组 `id/chapter/scene/start/speech/samples/stop/sub_end/end/caption/wav/sha256`。章标标题必须与 MP4 完全匹配，句时间使用相对整片的绝对格数，`samples` 记 WAV 有效采样数，`wav` 相对时间轴目录。缺少这些证据就用旧片模式。

`render.py` 默认给所有章节输出 24 fps 恒定帧率，封装后重新扫包。`verify.py` 提供时间轴且找到渲染凭据时，自动严格检查手机交付规格。再按 [独立实播](mobile.md) 用最终 MP4 做倍速、横竖屏回拖和真机检查。

## 5. 改动后再出一版

复制并编辑课稿新版本，保留不变的句 ID。按上一步生成新配音索引，外部录音仍可直接用 `wav`。示例使用同一套缓存，保留旧版文件。

```powershell
python -B -X utf8 "$S/scripts/course.py" plan "样课2.json" "计划2" --voices "配音索引2.json" --baseline "计划1/timeline.json"
python -B -X utf8 "$S/scripts/render.py" "计划2" "成片2" --cache "章节缓存"
python -B -X utf8 "$S/scripts/verify.py" "成片2/course.mp4" "检验2" --timeline "计划2/timeline.json" --shots --clips q03
```

两版都带命题清单时，先看 `coverage-changes.csv`，检查是否删掉了依据、变更了原文版本、排除页或命题去向。再看 `changes.csv` 的新增、移除、录音、口播、字幕、图文和时间差异。若出现“稿音不一致待复核”，先查是否误用旧录音，或仅修改了不影响发音的标点。按指定范围回听最终成片。硬错误会阻止生成或返回非零状态。诊断结果可能保留在检验目录。确认 `report.json` 的状态、实际检查数量和待复核项后再交付。
