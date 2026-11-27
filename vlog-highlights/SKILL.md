---
name: vlog-highlights
description: 本地分析视频场景属性，可选云端拼图描述评价，再本地加权筛选高光候选。用户要分析 vlog 高光、标记区间或在 Mac 与 Windows 间迁移流程时使用。不用于自动成片。
---

# 本地高光选择

## 执行边界

- 只读用户指定的素材目录。生成文件、模型和标注写到独立工作目录。
- 默认不上传任何素材。用户明确授权后，仅拼图和精简本地属性发送云端模型做描述与评价；先确认片段数和费用上限。不发送原视频、音轨、转写、身份信息或对话历史。
- 大模型只参与拼图描述与评价，不做全量选片或故事编排。后续阈值、权重和候选取段完全在本地执行。
- 保留全部片段与原始信号。加权分只是未经校准的候选依据，不是高光概率；美学分、CLIP 相似度、人脸微笑不能证明个人内容价值。
- 不生成剪映草稿或成片；导出高光记录供后续剪辑使用。
- 批量分析将详细日志写到本地文件，只回传成功数量、失败摘要和页面地址；不把完整索引或逐帧数据读入对话。脚本运行不消耗云端 LLM token，但 Agent 启动、排错和汇报仍消耗对话 token。

## 工作流

### 片段属性与自动候选实验

1. 读取 [安装与迁移说明](references/setup.md)、[属性实验说明](references/enrichment.md) 与 [完整运行与输出约定](references/workflow.md)。沿用已有 `manifest.json`；没有索引先运行本地分析器。长镜头按时间窗口细分，不仅依赖切镜检测。
2. 运行 `scripts/install.py --enrich`，再运行 `scripts/enrich.py --workspace "<索引目录>" --out "<独立实验目录>" --limit N --grid 3`。全量任务的 N 至少等于索引中的实际场景总数；只有明确试跑时才用 10。逐模块检查实际推理成功数量，下载成功不等于推理成功。重跑更小 limit 会缩小该目录的场景集合，抽样应另用输出目录。
3. 用户说“你读图”时，直接读取已有拼图，仅输出场景描述、可见事件、结构化评价与不确定项，通过 `scripts/import_agent_evaluations.py` 缓存，不再要求额外 API 凭据。图片入口拒绝时标记 `image_reader_blocked`，不改图绕过，也不根据本地标签编造描述。当前对话没有用量回执时将 token 和费用标为未知，不能假装是有真实 usage 的 API 调用。只有用户明确需要独立 API 时才使用 `scripts/describe_cloud.py` 的预算受限流程。
4. 运行 `scripts/rank_segments.py --workspace "<实验目录>"`，再运行 `scripts/serve_experiment.py --workspace "<实验目录>" --port 8878`，给出 `http://127.0.0.1:8878/`。
5. 检查模型失败状态、拼图时间、横竖画幅、权重重算、候选播放与 JSON 导出。候选使用原视频秒数；拼图事件是粗定位，没有事件时居中窗口不能宣称精确动作切点。
6. 不写入用户 `selections.json`。调整权重只读已有属性，不重新抽帧或调用云模型。报告真实 API usage、估算预留和未知的开发对话用量，不能混为一谈。
7. 用户要求完整素材报告时，把 `--limit` 提高到覆盖全部场景，核对 manifest 的视频和场景数。使用 `scripts/build_report.py` 生成含完整素材代理、拼图、场景预览与属性的单文件 HTML。首页用瀑布流依次呈现素材身份、亮点结论、候选数量与来源场景、原视频区间和推荐理由；工具数量、成功状态、真实返回与逐帧细节放在折叠区和二级界面。缺描述不等于没有亮点。宽屏页面不得强制把竖屏视频裁成横屏。报告含私有媒体，不默认上传公网。
8. 提供网页临时亮点合集：按素材顺序和原视频时间播放采用候选，自动切下一段，支持总进度、暂停、上一段和下一段；不渲染拼接成片。“不采用/恢复候选”只影响本页合集与 JSON 导出，不写入 `selections.json`，刷新前需导出。验收必须实际播放完整队列，核对每段源素材、起止时间、排除恢复和关闭暂停，并提供可访问的本地报告 URL。

### 人工标注模式

1. 确认素材路径、当前操作系统和可写的输出路径。缺少路径才询问用户。
2. 读取 [安装与迁移说明](references/setup.md)。运行 `scripts/install.py` 或对应平台安装脚本。默认安装 CLIP；语音转写按需开启。
3. 运行 `scripts/analyze.py --videos "<素材目录>" --out "<工作目录>" --clip`，再运行 `scripts/inspect_quality.py --workspace "<工作目录>"` 生成本地画质提示。对白检索需要额外安装语音依赖并添加 `--speech`。只改 UI 时不要重新分析视频。
4. 检查 `manifest.json` 的失败项和分析模式，不将未完成的索引说成全部成功。不因标签错误隐藏素材。
5. 运行 `scripts/serve.py --workspace "<工作目录>" --port 8877`，提供确切的 `http://127.0.0.1:8877/` 地址。
6. 验证标签筛选、短预览、快捷键、帧条拖选、边界微调、连续保存、草稿恢复和 JSON 导出。验证时使用独立测试工作目录，不往用户选择记录里加入测试标注。优先读取局部 DOM 和数值，避免整页快照、截图或批量素材进入对话上下文。
7. 引导用户按标签或画质优先级浏览，进入播放器后用 Space 播放、Q/E 标记、Enter 保存、J/K 切换，也可直接拖选。画质排序只建议查看顺序，疑似抖动/模糊/偏暗不代表没有内容价值，不自动排除素材。
8. 告知标注位置及当前限制。迁移到 Windows 时保留素材相对目录结构，重装依赖，不复制 Mac 虚拟环境。

## 脚本职责

- `scripts/enrich.py`：2×2 / 3×3 拼图和本地 CLIP、YOLO、Places365、人脸、美学、质量、音频与 VAD/Whisper 属性缓存。
- `scripts/describe_cloud.py`：唯一云端环节，描述和结构化评价、独立请求、预算预留、usage 台账、失败不自动付费重试。
- `scripts/import_agent_evaluations.py`：缓存当前对话模型实际读图的结果，保留图像指纹、读取失败和未知用量，不与独立 API 混记。
- `scripts/estimate_caption_tokens.py`：对成功缓存的描述与结构化 JSON 做本地参考分词估算，不冒充实际 provider usage。
- `scripts/build_report.py` 与 `assets/report.html`：核对全素材覆盖，生成结论优先的离线瀑布流、完整素材预览、工具细查和网页亮点合集。
- `scripts/check_report.py`：桌面/移动布局、离线无外部请求、完整队列实际播放、审片排除恢复、总进度跳转、区间播放、横向对比、本地重算和导出验收。
- `scripts/rank_segments.py`：合并有效云缓存，缺失项检查、本地权重阈值、候选起止、同源重叠抑制。
- `scripts/serve_experiment.py` 与 `assets/experiment.html`：只绑定本机的属性浏览、重算及候选导出，不修改原标注。

- `scripts/install.py`：独立虚拟环境、核心依赖、FFmpeg 二进制、可选 CLIP/Whisper 模型下载、安装检查。
- `scripts/install_mac.sh`：Mac 安装入口；优先已有 Python，否则使用已有 uv/Homebrew 安装 Python。
- `scripts/install_windows.ps1`：Windows 安装入口；缺少 Python 时使用 winget；可指定官方 CUDA wheel index。
- `scripts/analyze.py`：递归扫描、场景检测、长镜头细分、采样画面、低清预览、波形、标签、相似片段、可选转写；逐视频缓存。
- `scripts/inspect_quality.py`：使用已有预览视频，局部光流与全局运动估计辅助提示抖动，结合清晰度和亮度生成浏览优先级；不调用模型，支持缓存。
- `scripts/serve.py`：仅本机服务、视频 Range 请求、起止时间校验、原子保存、相对路径导出。
- `assets/index.html`：无外部 CDN 的选片界面。
- `scripts/smoke_check.py`：核心接口、标注校验、导出和缓存完整性验证。

## 数据约定

- `manifest.json` 记录来源目录、相对视频路径、片段、采样时间、分析模式和失败信息。
- `experiment.json` 保存 9 项本地工具的实际状态、返回与时间约定；`agent_evaluations.json` 保存拼图描述评价及覆盖状态；字段、导入格式和评分规则见 workflow.md。
- `candidates.json` 是 CLI 预设的候选，`report_highlights.json` 是 HTML 初始预设的候选；两套默认权重不同，不承诺结果数量相同。
- `selections.json` 是用户的标注事实来源，带 revision 防止多个页面相互覆盖。
- `/api/export` 导出 `highlights.json`，使用相对于素材根目录的路径、原视频起止秒数、备注和使用约束。
- 原视频文件名或相对路径变化会影响映射；素材变更后重新分析并检查旧标注，不静默替换。
- 视频预览经过压缩；当前是毫秒时间输入，不承诺逐帧剪辑精度。

## 交付

保留可访问的本地页面，报告分析成功/失败数量、启用的模型和标注位置。模型和二进制仅首次下载，已有缓存时本地推理不消耗云端 token。
Windows/CUDA 未在真实 Windows 环境验证时必须明确说明，不把跨平台代码等同于 Windows 实机验收。
发布时仅包含本 skill 的说明、脚本、模板、依赖清单和忽略规则；不上传原素材、生成的媒体内嵌报告、拼图、模型、环境、实际评价缓存、转写、密钥或调试日志。
