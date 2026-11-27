# 安装、运行与迁移

## 依赖清单

所有安装逻辑在 `scripts/install.py` 和平台入口内，不依赖系统预先装好 FFmpeg。

| 依赖 | 用途 | 安装与下载方式 |
| --- | --- | --- |
| Python 3.10+，推荐 3.11 | 脚本运行 | Mac 使用已有 Python/uv/Homebrew；Windows 优先已有 Python，否则 winget |
| Flask | 本机页面、视频服务和保存 | `requirements.txt` |
| imageio-ffmpeg | 带平台 FFmpeg 可执行文件的 wheel | `requirements.txt`；自动选当前平台二进制 |
| PyAV | 读取视频时长、画幅、音轨信息 | `requirements.txt`；无需额外安装 FFprobe |
| PySceneDetect + OpenCV | 场景边界、代表帧辅助选择 | `requirements.txt` |
| NumPy + Pillow | 波形、特征计算与图片处理 | `requirements.txt` |
| truststore | 使用操作系统可信证书下载 | `requirements.txt`；不关闭 TLS 校验 |
| PyTorch + torchvision + open-clip-torch | 本地标签与画面相似度 | `install.py --clip` |
| OpenAI CLIP ViT-B/32 权重 | 匹配预设英文标签，中文展示 | `install.py --clip`；约 354 MB，官方 URL，SHA-256 校验 |
| faster-whisper + CTranslate2 | 可选语音转写 | `install.py --speech` |
| Whisper small 权重 | 可选带时间戳转写 | `install.py --speech`；首次从 Hugging Face 下载 |

默认本地分析不需要 Qwen、云 API Key、剪映、Node.js 或额外的 FFprobe 安装。
用户授权的拼图描述与评价实验另见 [属性实验说明](enrichment.md)。用户说“你读图”时使用当前对话助手，不要求另配 API；仅可选独立 API 模式需要凭据与费用上限。其余特征、筛选、候选取段仍完全本地。
CLIP 是标签匹配模型，不生成完整画面描述。默认标签包括海边、航拍、山林、城市、美食、人物、水上活动、日落、室内和交通。

默认联网只用于下载安装包和模型。安装后本地分析与页面没有外部 CDN 或图片服务；可选云端脚本只上传已授权拼图及精简字段。
系统/公司网络证书需正常受信任；下载失败时检查证书、代理和官方地址，不使用不校验 TLS 的参数绕过。
Python 环境体积通常比视频分析输出大，首次安装会下载数百 MB 到数 GB，不等于 token 消耗。

## Mac

将下面的 `"/path/to/vlog-highlights"` 换成实际 skill 目录；路径含空格时保留引号。

```bash
bash "/path/to/vlog-highlights/scripts/install_mac.sh"
"/path/to/vlog-highlights/.venv/bin/python" "/path/to/vlog-highlights/scripts/analyze.py" --videos "/path/to/videos" --out "/path/to/workspace" --clip
"/path/to/vlog-highlights/.venv/bin/python" "/path/to/vlog-highlights/scripts/inspect_quality.py" --workspace "/path/to/workspace"
"/path/to/vlog-highlights/.venv/bin/python" "/path/to/vlog-highlights/scripts/serve.py" --workspace "/path/to/workspace" --port 8877
```

Apple Silicon 的 CLIP 自动选择 MPS；Intel Mac 或不可用时选择 CPU。若 MPS 出错，应检查 PyTorch 版本并在代码提供的 `--device cpu` 模式下重试。
已有 Python 3.10+ 时也可直接运行 `python3 scripts/install.py --clip`。
如果 Python 太旧且没有 uv/Homebrew，请先从 https://www.python.org/downloads/macos/ 安装 Python 3.11，再运行安装入口。不会自动执行远程 Homebrew 安装脚本。

## Windows

复制完整 skill 文件夹，不要复制 `.venv`。在 PowerShell 执行：

```powershell
& "D:\skills\vlog-highlights\scripts\install_windows.ps1"
& "D:\skills\vlog-highlights\.venv\Scripts\python.exe" "D:\skills\vlog-highlights\scripts\analyze.py" --videos "D:\旅行视频" --out "D:\vlog_workspace" --clip
& "D:\skills\vlog-highlights\.venv\Scripts\python.exe" "D:\skills\vlog-highlights\scripts\inspect_quality.py" --workspace "D:\vlog_workspace"
& "D:\skills\vlog-highlights\.venv\Scripts\python.exe" "D:\skills\vlog-highlights\scripts\serve.py" --workspace "D:\vlog_workspace" --port 8877
```

若组织策略禁止 PowerShell 脚本，不修改全局执行策略；改用已安装的 Python 执行：

```powershell
py -3.11 "D:\skills\vlog-highlights\scripts\install.py" --clip
```

安装入口缺少 Python 时使用官方 winget 包 `Python.Python.3.11`，没有 winget 时提示安装官方 Python：https://www.python.org/downloads/windows/。
安装 Python 时推荐勾选 Python Launcher 与 PATH；安装后可能需要重新打开 PowerShell。

### NVIDIA GPU

先确认 NVIDIA 驱动可用，使用 PyTorch 官方安装选择器确认适配驱动的 CUDA wheel index：https://pytorch.org/get-started/locally/。

```powershell
& "D:\skills\vlog-highlights\scripts\install_windows.ps1" -CudaIndex "https://download.pytorch.org/whl/cu128"
```

上面只是官方 wheel index 示例，不保证所有驱动都兼容。安装后分析器会自动选择 CUDA；可用 `--device cpu` 强制 CPU。
不把当前 Mac 的 torch 包复制到 Windows。常规 CLIP 的 CUDA wheel 自带运行时，但仍需要兼容的 NVIDIA 驱动。
Whisper 默认 CPU int8，避免额外 CUDA/cuDNN 依赖；本版本不启用 Whisper GPU 转写。

## 可选对白识别

```bash
python3 "/path/to/vlog-highlights/scripts/install.py" --speech
"/path/to/vlog-highlights/.venv/bin/python" "/path/to/vlog-highlights/scripts/analyze.py" --videos "/path/to/videos" --out "/path/to/workspace" --clip --speech
```

Windows 安装入口支持 `-Speech`。对白识别可能误识别音乐或环境声，文本仅辅助定位。

## 调整分析粒度与批量恢复

- 默认每约 2 秒采样画面；长镜头按最多约 8 秒分成浏览片段，不是最终剪辑边界。
- 更密集：添加 `--interval 1 --max-segment 6`，会增加本地计算和图片数量。
- 支持递归子目录和中文/空格文件名。
- 重跑同一命令会跳过已完成且源文件指纹、参数匹配的视频。中途退出时当前视频可能需要重跑。
- 改变采样参数或启用模型会重新分析对应视频；不会删除用户标注。
- 标签和“相似”不是高光判断，可能误匹配。全部素材入口保留，失败项会单独报告。
- 本机服务启动时载入索引；分析结束或修改索引后重启服务。
- 大批素材时相似匹配当前仍是平方计算量、逐行计算，不会建立整张平方矩阵；超大规模后续可换近邻索引。

## 标注保存与迁移

网页地址：`http://127.0.0.1:8877/`，只绑定本机，不开放到局域网。

### 快速标注

- 列表中按 Space 打开焦点/最近悬停的当前片段，开始播放。
- 播放器内 Space 播放或暂停，Q 标记开始，E 标记结束。
- Enter 保存并留在播放器；Shift + Enter 保存并切换下一片段。
- J/K 切换下一/上一浏览片段，遵循打开时的浏览队列顺序。
- 左右方向键微调播放位置 0.1 秒，Shift + 左右键微调 1 秒。
- 在帧条上按住拖选范围，可正向或反向；拖动两端手柄调整边界。
- 单击帧条只定位，不覆盖已选区间；放大后可横向滚动，靠近边缘拖动会自动滚动。
- 帧条手柄获得焦点时，左右键调整该边界；普通数字输入框保留原生输入行为。
- 备注、数字输入或下拉框获得焦点时，不抢占普通快捷键；备注框可用 Ctrl/Cmd + Enter 保存。
- 保存后按 Q 或开始新拖选会创建另一段，不覆盖刚保存的高光。重复 Enter 不会重复添加。
- 点击“本视频已选”区间可直接编辑；编辑模式保存修改原记录，N 切回新选区。
- 切换片段和关闭播放器暂存未保存草稿，当前页面内可恢复。草稿不落盘，刷新前应保存；未保存时会提示离开。
- 保存按钮固定在播放器底部，填写备注无需为保存按钮反复滚动。

### 本地画质提示

`inspect_quality.py` 只读取已有低清预览，用现有 OpenCV/NumPy 依赖计算，无需下载新模型。
默认约每秒 6 次采样，估计局部光流和全局平移/旋转变化。使用快速反复变化辅助判断疑似抖动，避免把平稳匀速运镜简单当作抖动。

“优先查看”按清晰度、运动稳定性和亮度调整浏览顺序，不是语义高光推荐。可切回按视频时间浏览；不会删除或自动隐藏素材。
“需检查画面”只筛选被提示疑似抖动、疑似模糊或偏暗的片段。
运动跟踪不足时不宣称画面稳定；主体运动、近景和光流误差仍可能误判。清晰度阈值也可能把低纹理画面当作模糊。
阈值是经验值，未经用户素材标注集校准，不承诺检测准确率。晃动的珍贵瞬间仍可以保留。
放大帧条只重排已有采样图片，不进行新的抽帧或模型推理。

- 自动保存文件：`<工作目录>/selections.json`。
- 导出按钮下载 `highlights.json`，含相对视频路径、起止时间、备注、使用约束。
- 多页面同时修改会触发 revision 冲突提示，不静默覆盖。
- 工作目录的 `media/` 存放低清预览、抽帧、特征和逐视频缓存；不修改原视频。
- skill 的 `.models/` 保存模型，`.venv/` 保存当前操作系统依赖，两者不进入仓库。
- `dependency-lock.txt` 记录本机安装版本用于排查；跨平台仍由安装脚本解析对应平台 wheels。
- 迁移 Windows 时保持视频文件夹内部相对路径不变，复制工作目录即可浏览已有预览和标注。用于后续剪辑时，把相对路径绑定到 Windows 的素材根目录。
- 在 Windows 重新分析时，新文件时间戳不同可能触发重算；相对路径相同时视频 ID 保持一致。
- 如果素材被替换、改名或改长度，务必检查旧选区；当前不会自动修复旧标注。

## 验证

```bash
"/path/to/vlog-highlights/.venv/bin/python" "/path/to/vlog-highlights/scripts/install.py" --check --clip
"/path/to/vlog-highlights/.venv/bin/python" "/path/to/vlog-highlights/scripts/smoke_check.py" --workspace "/path/to/workspace"
```

接口验证在独立临时目录保存测试标注，不污染用户标注。另需浏览器验收悬停播放、精确选区、刷新恢复及导出。
安装脚本可重复执行。Windows PowerShell/CUDA 仍需真实 Windows 环境验收，不能仅通过 Mac 测试就称已验证。
