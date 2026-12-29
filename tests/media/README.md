# Soft Forms 原创样片

交付的三段 MP4 在 `../../samples/`，均为 H.264 High、yuv420p、24 fps、无音轨。日常使用 MotionLab 无需执行这里的脚本。下列校验值只适用于这组受控样片。

| 文件 | 像素尺寸 | 时长 | 帧数 | 用途 |
| --- | --- | --- | --- | --- |
| A.mp4 | 640 × 360 | 8 秒 | 192 | 参考，左下角显示 000 至 191 |
| B.mp4 | 640 × 360 | 8.5 秒 | 204 | 片头有 12 帧额外运动，显示 -012 至 -001，后续与 A 共用画面 |
| portrait.mp4 | 360 × 640 | 3 秒 | 72 | 竖版重新排版，检验不同比例时的交互 |

## 读图复核

分别定位到 A 的 4.5 秒与 B 的 5 秒，左下角都应显示 **108**。B 上的蓝色矩形盖住第二行 Forms 的末尾。回到 A 的 3.5 秒与 B 的 4 秒，左右都应显示 **084**，标题应完整。

`ground_truth.json` 将遮挡时段写成 A 时间的左闭右开区间 [4, 5)，即源帧 96 至 119，对应 B 的 [4.5, 5.5)。原始 RGB 画面中只替换矩形 `[224, 176, 80, 80]`，依次为左上角 x、y、宽、高，单位为原图像素。编码后该时段的矩形外可能有轻微压缩差异。

`read_frame.py` 读取每个印刷帧号旁边的 8 位条码。深色代表 1，最高位在左侧，负数采用补码。请传入未经缩放的 640 × 360 Pillow 图像。这个辅助函数不适用于其他视频。

## 独立解码校验

在项目根目录执行下列命令。需要 Python 3.10 或以上版本、Pillow，以及可在命令行直接调用的 FFmpeg 和 ffprobe。

```sh
python tests/media/verify.py
```

脚本核对流信息，实际解码全部 468 帧，回读 A 和 B 的 396 个条码，检查雕塑在相邻帧间是否运动、受影响的帧区间及框内外 RGB 平均绝对差。加上 `--json check.json --sheet check.png` 可保存结果和四排原尺寸对照图。各排依次为源帧 000、084、108、120，左 A 右 B。这里使用 FFmpeg 解码。成品界面与浏览器的实测结果见项目的 TEST_REPORT.md。

## 可选的重新生成

在项目根目录执行，建议指定一个空目录。生成器会写入同名的 A.mp4、B.mp4、portrait.mp4。

```sh
python tests/media/generate.py --out rebuilt
python tests/media/verify.py --samples rebuilt
```

验证过的生成环境为 Debian 13、Python 3.12.14、Pillow 13.0.0、FreeType 2.14.3、g++ 14.2.0（C++17）、FFmpeg 7.1.5（含 libx264）。使用了系统的 Nimbus Sans Bold 和 DejaVu Sans Mono Bold 字体，文件位置见 `generate.py` 的 BOLD 和 MONO。生成环境不同可能改变像素或文件校验值。视频本身不依赖字体安装。

`knot.cpp` 逐帧生成沿三叶结曲线扫掠的波纹曲面，通过三角形光栅化、深度缓冲和光照着色得到橙红色立体造型。`generate.py` 使用 Pillow 排版、合成和缩小画面，将同一帧交给两路编码器，仅在指定时段为 B 加入蓝色矩形。固定 12 帧的闭合 GOP，使额外片头与遮挡边界都落在关键帧上。素材和代码均为本次任务原创，未打包第三方字体文件、编译器或编解码程序。

## 三站夜航 · 不同滚动节奏

另一组原创网页样片在 `samples/三站夜航/`。用 Playwright 在 1366 × 768 视口逐次设置真实滚动位置，读回 scrollY 并截图，再按 25 fps 编成无音轨 H.264。A 共 150 帧，B 共 162 帧。在浏览器渲染和编码之间固定时间步长，便于知道每个时刻的画面。这组素材不能用于推断页面运行速度。

第 40 / 54 帧时两侧均滚到 620 px，第 100 / 125 帧时均为 1240 px。B 在第二站裁切标题右侧，在第三站减淡实心圆。右下角八格为当前画面编号，最低位在左，白色代表 1。与 Soft Forms 使用不同的编号方式。

```sh
python -B tests/media/stations.py
python -B tests/media/stations.py --out rebuilt-stations --browser "浏览器可执行文件路径"
python -B tests/scrolling.py --out station-evidence
```

第一条独立解码核验随包视频。第二条从 [stations.html](stations.html) 重新渲染，并在新目录写入视频和两份逐帧轨迹。第三条使用原片通过工作台真实导入、框选、重新对齐、下载报告和项目，需预先设置 BROWSER_PATH。字体与编码器版本变化会影响字形和像素。主程序不读取这个目录内的测试、轨迹或答案。
