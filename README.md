# Codex Skills

这个仓库发布我日常使用的 Codex Skills，用来给 Codex 和其它兼容
`SKILL.md` 的 AI 编程 Agent 增加可复用工作流。

## Skills

### clarify-search

`clarify-search` 会在搜索前判断需求是否存在会改变检索结果的歧义：
明确的问题直接搜索；模糊、比较型或高风险问题则一次确认一个关键决策，
再整理为 Search Brief 并执行有证据支撑的搜索。

它目前支持：

- 豆包搜索 Custom API 的网页和图片搜索
- 按时间、域名、权威等级和内容格式限制结果
- 对探索、比较、技术选型、“最新”和“最热门”等请求采用不同证据策略
- 区分搜索结果、事实证据与最终建议
- 首次安全配置豆包搜索 API Key，之后在本机永久复用
- API Key 失效时重新配置；超时、限流和额度耗尽不会被误判为密钥失效
- 确定性测试、限流退避和凭据泄露防护

### building-c-concept-html-guides

`building-c-concept-html-guides` 用来创建精美的 C 语言概念 HTML 教程，
包含可视化图解、可运行示例、常见错误、响应式 QA 和可选的
Cloudflare Pages 部署检查。

### ecpt5-to-excel

`ecpt5-to-excel` 将 EC5 / 长庆设计造价编审软件的 `.ecpt5` 定概项目分别导出为
Excel，支持风电、光伏和 CBS 结构。

- 20 列树结构，含工程、分部、定额、主材与设备
- 定额人材机、项目其他费用、工程核对和来源说明
- 保留源金额及计算式文本，损坏工程明确标注部分导出
- 独立 Skill Judge：**A，110/120**；8 项边界自检通过
- 实际导出与历史交付比对：278,028 个数据单元格一致

运行环境需要 JDK 17+、Python，以及 Codex 提供的
`@oai/artifact-tool` 工作区依赖；解析所需 db4o JAR 已随技能提供。

安装地址：

```text
https://github.com/wsh-dot/codex-skills/tree/main/skills/ecpt5-to-excel
```

只安装上述 Skill 子目录，保留 `SKILL.md`、`agents/`、`references/`、
`scripts/`、`assets/`。安装后上传 ecpt5 并要求“导出为 Excel”，
或显式调用 `$ecpt5-to-excel`。

[安装与使用说明](docs/ecpt5-to-excel.md) · [评审与验证摘要](docs/reviews/ecpt5-to-excel.md)

### longform-video-course

把技术报告、论文或教材做成有中文口播、图解、章节和自测的长视频精读课。
也能接手已完成的课程，检查错读、漏讲和时长变化，保留旧版并按句修订。

- 按物理页定位图表和公式，记录原文重点对应的镜头、句子和时间码
- 分开维护字幕、口播和读音，支持现有 WAV 录音与可选的本地语音模型
- 让图示和字幕随关键词出现，保持公式、流程、网格和条形图的位置连续
- 先做完整难段样片，按静音看图、带声同步、窄屏阅读三项留下验收记录
- 所有章节按 24 fps 恒定帧距输出，逐帧核对主图和硬字幕，支持直开 MP4 的倍速与回拖检查
- 自动生成 MP4、SRT、离线学习页、听校页和版本差异表

[下载独立 ZIP](https://raw.githubusercontent.com/wsh-dot/codex-skills/main/downloads/longform-video-course.zip) · [安装与动图演示](docs/longform-video-course.md) · [分步样课与命令](skills/longform-video-course/references/animation.md) · [手机同步与验收](skills/longform-video-course/references/mobile.md) · [技能目录](skills/longform-video-course) · [踩坑与修复](skills/longform-video-course/references/casebook.md)

## 最推荐的安装方式

如果你的 AI 编程软件支持从 GitHub 安装 Skill，请优先使用对应的
**Skill 子目录链接**。

安装 `clarify-search`：

```text
https://github.com/wsh-dot/codex-skills/tree/main/skills/clarify-search
```

也可以把下面这段话直接发给 AI IDE：

```text
请从这个 GitHub 子目录安装 Skill：
https://github.com/wsh-dot/codex-skills/tree/main/skills/clarify-search

只安装 skills/clarify-search/ 目录。安装后的 Skill 根目录必须直接包含
SKILL.md、agents/、references/ 和 scripts/。
不要把仓库根目录 README.md 复制进 Skill 安装目录。
```

不要只把仓库根地址作为自动安装地址。真正可安装的 Skill 位于
`skills/<skill-name>/`；根目录 README 只是 GitHub 说明文档。

## Skill 目录结构

```text
skills/
  clarify-search/
    SKILL.md
    agents/
    references/
    scripts/
  building-c-concept-html-guides/
    SKILL.md
    agents/
  longform-video-course/
    SKILL.md
    agents/
    assets/
    references/
    scripts/
```

## 手动安装

先克隆仓库：

```bash
git clone https://github.com/wsh-dot/codex-skills.git
cd codex-skills
```

安装 `clarify-search` 到 Codex，Windows PowerShell：

```powershell
New-Item -ItemType Directory -Force `
  "$env:USERPROFILE\.codex\skills" | Out-Null

Copy-Item -Recurse -Force `
  ".\skills\clarify-search" `
  "$env:USERPROFILE\.codex\skills\clarify-search"
```

首次使用豆包搜索前，在安装后的 Skill 目录运行：

```powershell
python scripts/doubao_search.py --configure-key
```

命令会隐藏 API Key 输入，并将凭据保存到当前用户的本地配置目录。
API Key 不会写入 Skill 文件或 Git 仓库。

## 使用示例

```text
使用 $clarify-search，帮我调研 2026 年生产级 Agent 项目的技术栈。
```

```text
使用 $clarify-search，只用豆包搜索查找 OpenAI 官方 Logo 图片。
```

```text
使用 $building-c-concept-html-guides 创建一篇讲解 C 指针的 HTML 教程。
```
