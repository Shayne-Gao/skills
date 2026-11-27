# 场景属性实验

## 正确边界

本地场景检测与长镜头窗口 → 每片段抽帧、拼图、提取本地属性 → 唯一云端步骤为拼图描述与评价 → 缓存属性 → 本地权重与阈值 → 原视频候选起止秒数。
本轮不生成故事编排、剪映草稿或成片。十片段是覆盖抽样，不代表已选出十个高光。

## 安装与执行

先按 [完整运行与输出约定](workflow.md) 建立索引并确定场景总数。以下命令从 skill 根目录执行；`.runtime/sample` 是索引目录，`.runtime/experiment` 是独立属性目录。默认用当前对话助手读图，不运行独立 API。

Mac（全量示例中的 100 必须大于等于本次实际场景数，不是固定上限）：

```bash
bash scripts/install_mac.sh --enrich
.venv/bin/python scripts/analyze.py --videos "/path/to/videos" --out .runtime/sample
.venv/bin/python scripts/enrich.py --workspace .runtime/sample --out .runtime/experiment --limit 100 --grid 3
# 助手实际读图后保存结构化结果，再导入；不要求 API Key。
.venv/bin/python scripts/import_agent_evaluations.py --workspace .runtime/experiment --results .runtime/experiment/agent_evaluations_raw.json
.venv/bin/python scripts/rank_segments.py --workspace .runtime/experiment
.venv/bin/python scripts/serve_experiment.py --workspace .runtime/experiment --port 8878
```

导入文件格式见 workflow.md；没有成功读图不能自行生成评价。最后两个脚本不调用模型。
`http://127.0.0.1:8878/` 是属性实验界面；最终瀑布流报告使用下文的 8890 地址。改权重、阈值、最长时长、前后余量后点“本地重算”；导出的是候选，不是用户标注事实。

Windows：

```powershell
& scripts/install_windows.ps1 -Enrich
& .venv/Scripts/python.exe scripts/analyze.py --videos D:/videos --out D:/vlog_workspace
& .venv/Scripts/python.exe scripts/enrich.py --workspace D:/vlog_workspace --out D:/vlog_experiment --limit 100 --grid 3
& .venv/Scripts/python.exe scripts/import_agent_evaluations.py --workspace D:/vlog_experiment --results D:/vlog_experiment/agent_evaluations_raw.json
& .venv/Scripts/python.exe scripts/build_report.py --workspace D:/vlog_experiment --manifest D:/vlog_workspace/manifest.json --out D:/vlog_experiment/vlog-analysis.html
& .venv/Scripts/python.exe -m http.server 8890 --bind 127.0.0.1 --directory D:/vlog_experiment
```

需要属性实验界面时另开终端：

```powershell
& .venv/Scripts/python.exe scripts/serve_experiment.py --workspace D:/vlog_experiment --port 8878
```

CUDA index 的选择沿用 setup.md。`enrich.py` 默认 CPU，显式 `--device cuda` 才启用 GPU。Whisper 仍 CPU int8。
Windows 与 CUDA 尚未实机验收。不要复制 Mac `.venv`。

## 本地模块

`requirements-enrichment.txt` 安装 YOLO、MediaPipe、pyiqa、librosa、soundfile、faster-whisper。
torch、torchvision、open-clip 由安装器一并安装。FFmpeg 使用 imageio-ffmpeg 平台二进制。

| 模块 | 模型与下载来源 | 属性限制 |
| --- | --- | --- |
| CLIP | OpenAI ViT-B/32，发布方 SHA-256 校验 | 提示词相似度不是概率或可靠动作检测 |
| YOLO | Ultralytics 官方 GitHub assets，YOLO11n | 已知 COCO 类别；人数是单帧数量，不是唯一人数 |
| Places365 | MIT CSAIL 分类列表；官方 PyTorch 权重优先，HTTPS 失败时用固定版本与 SHA256 的第三方 ONNX 转换权重 | 365 类场景匹配；不等同于核实场所 |
| 人脸 | Google MediaPipe Face Landmarker | 人脸数量、微笑 blendshape，不识别身份或真实情绪 |
| NIMA / LAION | pyiqa 自动下载 IQA-PyTorch-Weights | 原生美学数值，不是高光 |
| CLIP-IQA | pyiqa 自动下载模型 | 画面质量信号，不是内容价值 |
| 音频 | librosa + faster-whisper 内置 Silero VAD | RMS、节拍候选、语音区域；节拍不能证明有音乐 |
| Whisper | Hugging Face Whisper small | VAD 无语音时跳过；转写可能幻觉 |

首次下载数 GB，模型存在 `.models`，环境存在 `.venv`。安装检查写 `model_status.json`，不覆盖已有片段属性。
新下载模型记录本地 SHA-256 不等于已和可信发布者摘要核对；CLIP 有独立发布摘要校验。
Places365 的旧官方站主要提供 HTTP，原先强行使用 HTTPS 导致握手失败。本版本不关闭 TLS 或回退明文下载，改用 Hugging Face 上 `mlboydaisuke/Places365-ResNet18-OpenVINO` 的 ONNX 转换文件：
revision `807a738ad0bf6c700d89c1f14f345b6e2877a940`，SHA256 `c076eeab9d1cc9679ffa08f93c2e3cb5c74734577b2c7221a60f53c57567042a`。
来源为第三方转换，模型卡声称与上游输出相符，本机未和原始 PyTorch 权重独立做等价比较。使用已有 ONNX Runtime CPU，不需要 OpenVINO 或 Intel 硬件。来源、摘要和原始下载错误进入模块元数据。
Whisper 在 VAD 检出语音但模型返回空文本时，会保留该明确原因，不能标成“没有语音”；旧版缺少原因的空文本缓存会重跑。
下载不关闭 TLS 检查。失败字段标 unavailable/failed，不伪造数值；重跑会重试失败模块、复用成功字段。
缓存包含源文件大小、mtime、区间、schema、拼图规格；模型或提示词更换需要新输出目录或更新 schema，不能静默复用旧属性。
许可证分别核查：Ultralytics 的 AGPL/商业条款，pyiqa 及各权重的数据和非商业条款可能影响再分发。个人实验不等于获得商业授权。

## 当前对话模型直接读图

用户说“云端就是你”“你自己读拼图”时，直接用当前对话的图片读取能力，不要求额外 API 凭据。
每场景只读取时间戳拼图，保留原始描述、可见事件、动作清晰度、视觉独特性、评价理由和不确定项。
读取入口拒绝的图片写 `image_reader_blocked`，不裁切、转码或换入口绕过拒绝，也不依据本地标签冒充视觉描述。
`agent_evaluations.json` 与独立 API 台账分开；input/output/total 和费用没有平台回执时为 null，不能报 0。
图片读取次数不是模型推理次数。保留缓存后改权重不再读图。

```bash
.venv/bin/python scripts/import_agent_evaluations.py --workspace .runtime/experiment --results .runtime/experiment/agent_evaluations_full_raw.json
```

导入器保留仍匹配图片指纹的旧结果，合并新场景，不覆盖用户标注。

## 完整离线 HTML

先提高分析上限，核对 manifest 中全部视频与场景已覆盖，再生成报告。示例素材为 18 视频、39 场景：

```bash
.venv/bin/python scripts/enrich.py --workspace .runtime/sample --out .runtime/experiment --limit 100 --grid 3
.venv/bin/python scripts/check_experiment.py --workspace .runtime/experiment --source-root "/path/to/videos" --expected-segments 39 --require-places
.venv/bin/python scripts/build_report.py --workspace .runtime/experiment --manifest .runtime/sample/manifest.json --out .runtime/experiment/vlog-analysis.html
.venv/bin/python scripts/check_report.py --html .runtime/experiment/vlog-analysis.html
.venv/bin/python -m http.server 8890 --bind 127.0.0.1 --directory .runtime/experiment
```

预览 `http://127.0.0.1:8890/vlog-analysis.html`，也可直接打开生成的 HTML。媒体内嵌，文件比普通网页大；本例约 59 MB，包含 18 个完整素材代理、场景预览和拼图，含私有内容，不默认公开发布。
首页为瀑布流审片：素材编号与原文件名 → 是否找到亮点、几个候选来自几个场景 → 原视频区间与推荐理由 → 默认折叠的 9 项本地工具状态、真实返回与二级逐帧详情。未获得描述时不声称没有亮点。另提供全部场景、宽屏横向量表对比、可调亮点建议、两段并排比较和 JSON 导出。
“播放亮点合集”按素材编号和原视频时间连续播放采用候选，自动切换源文件，并提供总进度、暂停、上一段、下一段、静音和全屏。只是浏览器区间队列，切换可能短暂缓冲，不渲染成片、不添加音乐。“不采用/恢复候选”只影响当前页面的合集和导出，不改原有 `selections.json`；刷新前需导出记录。
默认动作清晰度 2、独特性 1、美学 0.5、质量 0.5、阈值 0.65、最长 4 秒；这里只是试验权重，不是经过个人偏好校准的标准。
未获得视觉描述的场景展示本地字段，但默认不进入需要语义评价的亮点列表。Windows/CUDA 仍未实机验收。
`check_report.py` 使用 Playwright 和 Chrome，仅是开发验收依赖，不是打开报告的运行依赖。当前为本轮 18 素材 / 39 场景 / 10 候选的回归用例，不能直接用其固定数量断言验收别的素材集。通用数据校验使用 `check_experiment.py --expected-segments N --require-places`（要求全模块、3×3 拼图）。

## 可选独立 API

初版适配直接 OpenAI `gpt-4.1-mini`。由 Agent 查验官方价格并配置；不能假定用户已有账号、凭据或当前对话平台提供独立 API。
每次只传一张拼图与精简字段，不传原视频、音频、全文转写、dense 坐标、embedding 或聊天历史。
评价为动作清晰度、视觉独特性，各 0..1，附证据与不确定项。它们不是最终高光决定。

非秘密配置包含 `base_url`、`model`、`key_env`、`input_usd_per_million`、`output_usd_per_million`、`pricing_source`、`pricing_verified_at`（epoch，七天内）。
凭据通过指定环境变量读取，不写进 skill、页面、导出或仓库。调用入口：

```bash
.venv/bin/python scripts/describe_cloud.py --workspace .runtime/experiment --config /path/to/nonsecret-config.json --allow-cloud --limit 10 --budget-usd 3
```

调用前持久化预算预留，返回后记录原始 usage 与按已核实单价计算的费用，不等于服务商最终账单。
`cloud_usage.json` 保留请求指纹、模型、价格、input/output/total、响应 ID、耗时和状态。超时可能收费，保留未知预留且不自动重试。
成功缓存按图片、精简字段、提示词和模型匹配。失败需先核对台账，不删除历史请求来强行重试。
拼图不自动省 token；实际用量以 API usage 为准。开发对话消耗无法从这张台账取得。

## 本地评分与取段

- 美学组：NIMA 与 LAION 各按 `(mean-1)/9` 截到 0..1 后平均，只算一个权重，避免两个相关分重复计权。这是实验刻度，不是经过用户样本校准的统一量表。
- 质量：CLIP-IQA 原生 0..1。动作清晰度和独特性取有效云端评价。
- 微笑与语音占比默认权重 0，用户显式调高才参与；没有语音价值识别，也不自动把微笑当高光。
- 缺失项不补 0；活跃权重未全覆盖时分数为 null，不展示部分归一化的可比较推荐分，也不自动入选。可将缺失项权重设为 0 做纯本地实验。
- 有拼图事件时选最长事件并加前后余量，再按最长取段限制裁为居中窗口；没有事件时仅用片段居中窗口。快速瞬间可能被均匀抽帧漏掉，不承诺精确切点。
- 同源时间重叠候选按得分保留较高项。不删原素材、不改标注、不执行剪辑。

输出 `experiment.json`、`cloud_usage.json`、`candidates.json` 和 media。页面导出的参数与候选在下载 JSON 中，页面不会自动落盘保存权重。
