# 完整运行与输出约定

## 输入与目录

- 从 skill 根目录执行下面命令。用户只需给出素材路径、操作系统，以及要处理全部素材还是指定数量；缺少这些必要信息才询问。
- 默认走“本地工具 + 当前助手读拼图”，不要求用户提供 API Key。上传拼图前确认授权；不上传视频、音轨、转写或身份信息。
- 原素材目录只读。索引目录与属性目录分别保存生成数据，不使用原素材目录作为输出目录。
- `.venv/` 是当前系统环境，`.models/` 是安装器及主要模型缓存，`.runtime/` 是建议的本地输出目录。第三方库在单独运行时也可能使用系统默认缓存；需要统一位置时设置 `HF_HOME`、`TORCH_HOME`。这些目录不进 Git。

## 从零运行

以下为 Mac；Windows 用 `scripts/install_windows.ps1 -Enrich` 安装，并将 Python 路径换成 `.venv/Scripts/python.exe`。完整 Windows 示例见 enrichment.md。

```bash
bash scripts/install_mac.sh --enrich
.venv/bin/python scripts/analyze.py --videos "/path/to/videos" --out .runtime/sample
.venv/bin/python scripts/enrich.py --workspace .runtime/sample --out .runtime/experiment --limit 100 --grid 3 --device cpu
```

1. 安装器创建独立环境、安装核心与全模块依赖、下载模型，执行 `pip check`；模块下载检查写 `model_status.json`。检查实际状态，不能把安装器退出成功当成全部模型加载成功。
2. 分析器用 PyAV 读取元信息，PySceneDetect ContentDetector（阈值 27）检测镜头，长镜头按 `--max-segment`（默认 8 秒）细分浏览窗口；FFmpeg 生成完整素材代理与代表帧。窗口不是最终剪辑边界。
3. 从 `manifest.json` 统计素材数和 `videos[].segments` 总数 N。全量运行时将 `--limit` 设为至少 N；默认 10 只是试跑数量。采样顺序为每个素材最长窗口优先，再逐层补其他窗口，不是高光排序。
4. 同一属性目录重跑只保留本次 `--limit` 范围内的场景；不要用更小的 limit 意外缩小已有报告。需要抽样或换网格、设备、版本时使用独立输出目录。
5. 每场景默认 3×3 取 9 帧：`start + (end-start)*(i+0.5)/9`。按左至右、上至下展示原视频秒数，保留横竖比例。支持 `--grid 2`；快速事件可能被均匀采样漏掉。
6. 默认运行全部 9 项本地模块；`--modules clip,yolo,...` 可单独补跑。未取得结果保留 unavailable/failed 与原因，成功的空检测也保留。

只改权重或 HTML 时，不重新切场景、抽帧或调用模型。升级切场景依赖可能改变窗口，不应静默替换旧索引与已绑定的读图评价。

## 本地工具输出

`experiment.json` 顶层记录 `schema`、`device`、`modules` 和 `segments`。每场景记录 `id`、素材相对路径 `video`、原视频 `start/end`、画幅、帧率、源指纹、采样 `frames`、`contact_sheet`、`preview` 与 `fields`。

`modules.<name>.status=ready` 只代表模型加载成功。实际推理看 `segments[].fields.<name>`：

```json
{"status": "ok", "data": {}, "seconds": 0.123}
```

上面是字段形状示例，`data` 内容按下表填写，不是所有工具返回空对象。失败形状为 `{"status":"failed","error":"实际错误"}`；模型不可用为 `unavailable`。有些加载失败记录没有逐场景耗时，不能编造。

| 名称 | 返回字段 | 时间与解释 |
| --- | --- | --- |
| `clip` | `groups.scene/content/appearance` 中的 label、similarity | 多帧平均文本相似度；不是概率，也不输出逐帧描述 |
| `yolo` | `max_observed_count`、`per_frame` | per_frame 按采样顺序；聚合数是单帧峰值，不是唯一人数 |
| `places` | `matches` 中的 label、model_score | 多帧聚合 Top3 分类；不是实际地点核验 |
| `face` | `frames[].faces`、`smile_signals` | 按采样顺序；不识别身份，微笑线索不是情绪 |
| `nima` | `mean`、`per_frame`、`lower_better` | 原生美学量表，按采样顺序 |
| `laion` | 同上 | LAION 美学量表，不代表内容价值 |
| `clipiqa` | 同上 | 画质信号，不是高光概率 |
| `audio` | `has_audio`、RMS、peak、tempo_candidate_bpm、beat_times、speech_regions | 16 kHz 单声道；beat_times、speech_regions 相对当前场景起点，转换原视频时间需加 start |
| `whisper` | `transcript[].start/end/text`，空输出的 `reason` | 时间相对当前场景；可能幻觉，不发给云端 |

无已知物体、无人脸、无音轨、无语音都是有效负结果，不是“未运行”。Whisper 的“无音轨”“VAD 无语音”“VAD 有语音但模型无文本”必须区分。更细返回、模型下载来源、许可证与 Places365 回退说明见 enrichment.md 及 `scripts/enrich.py`。

## 当前助手读图与缓存

1. 按场景 id 读取 `contact_sheet` 指定的原拼图，只把实际看到的内容写入结果。复用指纹匹配的成功评价，避免重复读图。
2. 采用 `scripts/describe_cloud.py` 中 `PROMPT` 的约束：中文可观察描述，最多 3 个可见事件，原视频秒数且在场景范围内；不猜身份、关系、具体地点、情绪或音频，不编造采样间事件。
3. `action_clarity`（页面“动作可辨性”）与 `visual_distinctiveness`（“画面辨识度”）均为 0..1 主观评价，必须附理由。不是 YOLO/CLIP 输出、置信概率或最终高光判定。没有可见事件时 `events=[]`，不能伪造动作时间。
4. 读图工具拒绝时，保留实际工具名与错误原文，写 `image_reader_blocked`，不加 caption，不裁图、转码或换入口绕过。
5. 保存如下结构到属性目录的 `agent_evaluations_raw.json`。这是形状示例，必须替换为当前场景 id 与实际结果，不能拿示例评价冒充读图。

```json
{
  "source": "current_conversation_visual_model",
  "usage": {
    "input_tokens": null,
    "output_tokens": null,
    "total_tokens": null,
    "cost_usd": null
  },
  "results": [
    {
      "segment_id": "REPLACE_WITH_ACTUAL_SEGMENT_ID",
      "status": "ok",
      "caption": {
        "description": "填写实际观察到的描述",
        "events": [],
        "evaluation": {
          "action_clarity": 0.5,
          "visual_distinctiveness": 0.5,
          "reason": "填写实际画面证据，不沿用示例数值"
        },
        "uncertain": ["填写实际无法确认的内容"]
      }
    }
  ]
}
```

拒绝行格式为 `{"segment_id":"实际id","status":"image_reader_blocked","error":"工具名及实际错误原文"}`。普通网络失败先记录在本地日志，不能标成内容拒绝；未完成的场景保持缺评价，并明确报告数量。

```bash
.venv/bin/python scripts/import_agent_evaluations.py --workspace .runtime/experiment --results .runtime/experiment/agent_evaluations_raw.json
.venv/bin/python scripts/estimate_caption_tokens.py --workspace .runtime/experiment
```

导入器验证 id、重复项、数值与事件范围，绑定拼图字节和源指纹，合并仍有效的旧缓存。必须核对成功、拒绝、未处理数量与 N，未全覆盖不得称全部分析完成。

Token 估算只对成功 caption 用 `cl100k_base`、`o200k_base` 重分词，分别统计描述与紧凑 JSON；不含图片、prompt、历史、推理或开发对话。当前对话无真实 usage 回执时 actual 与费用为 null，不报 0。独立 API 是可选通道，授权、凭据、近期价格核实与预算规则见 enrichment.md。

## 亮点策略

先合并指纹匹配的读图缓存与本地字段，再调用 `rank_segments.py`，不再请求大模型选片。

- `action`、`distinctiveness`：取实际读图评价。
- `aesthetics`：NIMA 与 LAION 各按 `clamp((mean-1)/9, 0, 1)` 归一化后平均，避免重复计权；若只有一项有效则使用该项。此刻度未经偏好校准。
- `quality`：CLIP-IQA；`smile`：采样脸部微笑线索最大值；`speech`：VAD 语音区间总长度 / 场景时长，截到 0..1。默认不把微笑和语音作为价值判断。
- 所有启用项有值才计算 `sum(weight*signal)/sum(weight)`；缺启用项时 score=null，不自动入选，不用剩余项归一化来伪装完整分数。
- 分数达到 threshold 且覆盖率为 1 才成为候选。权重范围 0..10，总和必须大于 0；阈值 0..1，最长时长 0.5..30 秒，前后余量 0..5 秒。
- 有事件时选最长可见事件，前后各加默认 0.4 秒并限制在场景内；超最长时长取居中窗口。无事件则取场景居中窗口。均为粗定位，不承诺精确动作切点。
- 同素材重叠候选按分数保留较高项，标记 suppressed_overlap，不删除原场景。

CLI / 属性实验页默认权重为 action、distinctiveness、aesthetics、quality 各 1，threshold=0.55；HTML 报告默认 action=2、distinctiveness=1、aesthetics=0.5、quality=0.5，threshold=0.65。两者 smile/speech=0、duration=4 秒、padding=0.4 秒。这是两套实验预设，不应宣称相同参数或固定高光数量。

```bash
.venv/bin/python scripts/rank_segments.py --workspace .runtime/experiment --threshold .65 --duration 4
```

CLI 可加 `--weights "/path/to/weights.json"`，JSON 必须包含 `action/distinctiveness/aesthetics/quality/smile/speech` 六项。HTML 在折叠规则区调整后本地重算；参数只进导出，不自动写回缓存。

## HTML 与交付

```bash
.venv/bin/python scripts/check_experiment.py --workspace .runtime/experiment --source-root "/path/to/videos" --expected-segments 39 --require-places
.venv/bin/python scripts/build_report.py --workspace .runtime/experiment --manifest .runtime/sample/manifest.json --out .runtime/experiment/vlog-analysis.html
.venv/bin/python -m http.server 8890 --bind 127.0.0.1 --directory .runtime/experiment
```

将 39 换成实际 N。`build_report.py` 要求输出父目录存在、索引场景 id 集合与属性场景集合完全一致，以及完整素材 proxy 和场景媒体文件都存在；缺失时先补齐，不包装成完整报告。

- 模板是 `assets/report.html`，脚本内嵌完整素材代理、场景代理、拼图及属性，生成离线单文件；打开不需要 Python、API 或 CDN。数据中的 `<` 被转义，避免文件名或转写结束 script 标签。
- 首页按素材身份、结论与数量、来源场景和原视频区间、推荐理由排序，工具证据默认折叠。缺评价不等于没有亮点；提供全部素材，不隐藏失败项。
- 网页合集按素材编号和原时间连续播放采用候选，支持总进度、暂停和跳段。不是故事编排或实际拼接文件；源文件切换可能缓冲。
- 不采用/恢复仅影响当前页面及导出；刷新前导出。原 `selections.json` 不被修改。
- 浏览器导出 `vlog-highlight-suggestions.json`，包含相对素材路径、原秒数、参数、采用候选与 review_decisions。脚本另外生成 `report_highlights.json`（报告初始规则）和 `candidates.json`（CLI 规则），二者不是人工确认的标注。
- 给用户确切 URL：`http://127.0.0.1:8890/vlog-analysis.html`；确认 HTTP 可访问且页面实际渲染、素材播放正常。只 HTTP 200 不算交互验收。

开发浏览器测试需 `.venv/bin/python -m pip install -r requirements-dev.txt` 与已安装 Chrome；报告浏览本身不需要这些。`check_report.py` 是本轮固定样本回归，运行需相同 18 素材 / 39 场景 / 10 候选，私有样本不随 skill 上传。其他素材集应按本页验收素材数、候选数、横竖布局、每段实际播放起止、完整连播、不采用恢复、工具二级详情及 JSON 导出。

## 文件与发布范围

发布 `SKILL.md`、`references/`、`scripts/`、`assets/`、依赖清单和忽略规则。不要提交 `.runtime/`、`.models/`、`.venv/`、实际拼图、视频、生成报告、读图缓存、转写、调试日志、密钥或本机依赖锁定文件。

新机器从依赖清单重新安装，不复制 Mac 环境。模型可能有各自许可限制，发布脚本不等于获准再分发权重。Windows/CUDA 目前未实机验收，应明确说明。
