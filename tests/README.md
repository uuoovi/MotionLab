# 复跑验收

仅使用工作台时无需安装以下依赖。双击上一级的 `index.html` 即可。所有测试在独立浏览器环境运行，不使用个人浏览器配置。执行命令时请在解压后的 MotionLab 目录中，使用干净的输出目录。

## 最短复跑路径

准备 Python 3.12、可启动的桌面版 Chrome 或 Edge，以及 [requirements.txt](requirements.txt) 中的软件包。安装测试依赖需要本机已有对应包或可用的包源。可以使用虚拟环境。Playwright 直接启动指定的浏览器，免装它自带的浏览器。

下面的 PowerShell 命令假设原包保存在解压文件夹的上一层，实际路径可自行替换。Windows 的命令按标准路径编写，本次实际运行在 Linux。

```powershell
python -m pip install -r tests/requirements.txt
$env:BROWSER_PATH = "C:\Program Files\Google\Chrome\Application\chrome.exe"
python -B tests/run_all.py --zip "..\MotionLab.zip" --core-only --out "..\核心复跑"
```

使用其他浏览器时，将路径换为 Edge 可执行文件的实际位置。Linux 示例可在安装相同 Python 依赖后运行。

```sh
export BROWSER_PATH="/usr/bin/google-chrome"
python -B tests/run_all.py --zip "../MotionLab.zip" --core-only --out "../核心复跑"
```

- `--core-only` 执行 T1–T5、T6 和内置样例首次导出计时。无需 FFmpeg，也不依赖摄像头。T7 需请未接触素材和代码的读者只看导出的单份报告。
- 去掉 `--core-only` 后再执行 9 组回归。传 `--extras` 后再加 9 组媒体与工具检查。`--long` 增加六分钟双片检查，建议单独预留 600 MiB 临时空间。`--demo` 额外实际录制操作并核验视频。选项可在同一命令组合。
- 传 `--zip` 时先比较压缩包和当前解压目录内的交付文件。文件列表或字节不一致会中止，避免把另一版的结果算在该包上。若已改动代码，请省略此参数，让脚本打包当前版本。解压工具如果改写换行符、中文文件名或跳过附件，也会导致校验不通过。
- 运行器分项写入 `run.json` 和对应日志。单项失败后其他检查仍会继续，最终返回非零状态。被中断时查看 `plan`、`checks` 和最后一份日志。不要从未执行的项目推断结果。
- 这些秒数是带固定输入的自动化用时。请另让首次使用者打开应用、阅读指南、自己判断和填写，再从打开网页计时到下载首份报告。

## 其余依赖与完整复跑

扩展项需要命令行可调用 FFmpeg 和 FFprobe，本次用 7.1.5，启用 libx264、libvpx、AAC、libass 及常规图像滤镜。光流需 OpenCV，无声演示字幕用 Noto Sans CJK SC。重新生成样片的字体、编译器和浏览器设置另见 [media/README.md](media/README.md)。请预留几百 MB 临时空间。

```sh
python -m pip install opencv-python-headless==4.13.0.92
ffmpeg -version
ffprobe -version
python -B tests/run_all.py --zip "../MotionLab.zip" --extras --long --demo --out "../整包复跑"
```

## 证据与单项执行

测试代码通过可见控件、真实文件选择器、视频元素、画布像素和实际下载内容取证。用于受控样片的尺寸、偏移量、帧号和框坐标仅保存在测试目录。入口均从本地文件加载，主流程置于浏览器离线模式。可选网页录制的 HTTP 用例启用临时回环服务，监听 127.0.0.1，用完即关闭。

| 输出子目录 | 验证内容 |
| --- | --- |
| `acceptance` | T1–T5 的过程截图、读出的编号、像素及热图验证、异常输入。汇总为 `results.json`。 |
| `T6`、`first` | 从 ZIP 在新目录重走流程，另起禁用脚本的离线浏览器检查独立报告。`T6.json` 和 `first.json` 中的 `actions` 为累计秒数。 |
| `smoke`、`transport` | 首次带图导出、独立及联动播放、速度、微调、跳转、严格边界。 |
| `annotations`、`project` | 绘框、缩放移动、增删改、文字安全、历史记录、导出、项目绑定与错误恢复。 |
| `curve`、`views`、`review` | 真实差异曲线、滑动对比、两种目标视口和小窗口、帧起点对齐与初次体验。 |
| `region`、`resilience` | 框内平均 RGB 与绝对差独立计算、快速重定位、中断拖框、未提交时间码、范围及同内容文件重绑。 |
| `media`、`edges`、`phone` | 逐帧验证原片，检查时间戳间隙、音轨、旋转、变帧率、转向、缩放，以及 1080 × 1920 竖屏 H.264。 |
| `scrolling` | 真实网页画面两次校准。三站夜航项目可与主包下同名的两段视频重新绑定。 |
| `tracks`、`capture` | 7 组派生文件的 PTS 交叉核验、剪辑项目恢复、浏览器 MediaRecorder 实际重录。后者要求浏览器提供 VP8、VP9、H.264 编码能力。 |
| `record`、`viewports`、`flow` | 固定滚动网页录制、四视口诊断和光流命令行工具的正反用例。 |
| `session` | 两段 1920 × 1080、每段 8640 帧的长片，设备像素比 1.25，重命名反序绑定，逐个核对 12 条记录的 24 张图。由重复的 8 秒原创素材生成，通过绝对时间戳另验每次跳转。 |
| `demo` | 真实操作视频、导出件和 `demo.json`，含每条字幕的起点及视频时长。 |

Edge 下载文件时有时会打开自己的下载面板。`edges/edges.json` 的 `browser_ui` 单列 `edge://downloads-hub`、`edge://resources`、`edge://fileicon` 三类内部地址的实际请求数。除本地文件、内存数据和这些浏览器内部地址以外的其他请求都记录到 `external`，并让该项检查失败。

单项测试通常支持 `python -B tests/名称.py --app . --out 新目录`。以下为常用的其他入口。

```sh
python -B tests/offline.py --zip "../MotionLab.zip" --out "../单测交付"
python -B tests/offline.py --zip "../MotionLab.zip" --sample --out "../单测计时"
python -B tests/media/verify.py --json "../原片.json" --sheet "../原片.png"
python -B tests/tracks.py --record --out "../录制解码"
```

在不同环境录制的帧数、媒体文件校验值、自动化用时、浏览器色彩转换结果都可能不同。复核时以该次真实解码和页面显示为准。不要把样片的实测数值当作其他视频的通过标准。
