# SDK 实际操作演示

[观看 / 下载 MP4](pcb-dataset-intro.zh-CN.mp4) · [真实执行日志](demo-transcript.txt) · [机器可读日志](demo-session.json) · [画面总览](intro-contact-sheet.jpg)

100 秒，1600 × 900，24 fps，H.264，静音。直接展示实际操作与结果：加载版本对、查看父子关系、访问文件 / 结构化数据 / 图像、保存真实 PNG，再导出并读取 JSONL。

这是**真实执行日志的终端回放，加上实际产物展示**，不是桌面屏幕录制。命令、输出、退出码和耗时由 [capture_demo.py](capture_demo.py) 实际执行并记录；[build_demo.py](build_demo.py) 读取记录生成画面，不伪造 SDK 输出。代码分段显现和结果停留时间经过编辑以便阅读，加载及 CLI 导出的真实等待均保留。

**本次使用已经下载并验证的本地缓存。** 加载耗时 4.080 秒、CLI 导出耗时 5.434 秒，只说明这次固定预览的缓存读取与导出速度，不代表首次下载耗时，更不代表全量数据能在数秒内下载。首次使用需要下载相应密文与图像包；该过程没有在本片中计时。

## 实际操作与结果

| 视频时间 | 实际操作 | 本次真实结果 |
| --- | --- | --- |
| 00:00–00:12 | `load_dataset("preview", identity=os.environ["PCB_DATASET_KEY"], ...)`，遍历数据 | 3 个通过严格图像条件的训练版本对；耗时 4.080 秒 |
| 00:12–00:20 | 读取 `sample.record()`、`before`、`after` | `parent_is_explicit=True`；首对为 1 原理图 / 1 PCB → 5 原理图 / 3 PCB |
| 00:20–00:32 | 读取 `doc.file`、`doc.data`、`doc.image` | 原理图 `822_1`：503,573 字节 EPRU、1,908 条记录、1600 × 1174 RGB；PCB6：1,899,705 字节、6,158 条记录、737 × 608 RGB |
| 00:32–00:40 | 对前后状态执行 `doc.image.save(target)` | 实际保存 4 张 PNG，输出文件名、文档名和尺寸 |
| 00:40–00:54 | 打开刚保存的 PNG | 前后工程状态对比 4 秒；随后原理图、PCB 各以大画面显示 5 秒 |
| 00:54–01:08 | 用文档 ID 集合找出最后一对的新增文档，保存并打开 | 原理图 5 → 6，新增 `c33509da30b35caa`；PCB 3 → 4，新增 `2fc268733bf8871c`；分别显示新增文档的大图 |
| 01:08–01:18 | `python3.13 -m pcbdata.cli export-pairs ...` | 新建 `training-preview/samples.jsonl`；实际耗时 5.434 秒，退出码 0 |
| 01:18–01:30 | 读取实际 JSONL 与输出目录 | 3 行样本、4 个完整工程、15 份文档片段、15 个结构化 JSON、17 张去重 PNG、0 行排除记录 |
| 01:30–01:40 | 打开首行样本中的文档字段，检查图像路径 | 显示原件、JSON 和图像的真实相对路径；`image exists=True`，`build state=complete` |

首对的图像并排展示的是**工程状态**，各端取首份文档，并不把不同文档 ID 声称为同一文档修改。初始空页 / 空 PCB 是来源明确记录的有效初始状态，只短暂展示。最后一对的新增文档则通过 ID 差集识别。

完整 JSONL 和工程原件留在本地演示工作目录，不随视频公开上传。仓库只包含已获授权展示的 6 张 SDK 保存图像、执行日志与生成器；解密密钥、token 及真实私密路径没有入画或进入日志。

## 样例来源与署名

本片所示工程为 **[量子存储 硬盘盒](https://oshwhub.com/bruceyuchiqing/quantum-storage-hard-disk-box)**，工程 UUID 为 `53b750d85ef1420ab881e06197189674`。来源页面账号为 **bruceyuchiqing**，取自原始元数据提供的 URL；该快照没有单独的作者显示名字段，因此不推测作者姓名。

原始 `revisions.json` 的 `/project` 声明 **[CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/)**。本目录中的演示视频、封面及样例图像沿用此许可；SDK 代码的许可见仓库根目录。来源元数据对象、固定 catalog 版本及署名依据记录于 [demo-attribution.json](demo-attribution.json)。

图像由官方嘉立创 EDA `4.1.126` 渲染，经 SDK `doc.image` 读取为 RGB，再由 `image.save` 保存。视频进行等比缩放、并排编排并添加操作标签，没有合成或重绘电路内容。图像原文件及 SHA-256 保存在日志中，可与 [demo-images](demo-images) 核验。

## 复现实际执行

先按仓库根 README 安装 SDK、训练依赖与 `age`。密钥仍由维护者私下交付，不在仓库中；将配置放进环境变量，不要把真实值写入公开终端录制或日志。

```sh
# PCB_DATASET_KEY：密钥文件路径
# PCB_DATASET_CACHE：SDK 缓存路径
# AGE_BIN：age 可执行程序路径
# 运行前在私密环境中设置以上变量；不会输出它们的值。

python docs/media/capture_demo.py \
  --work /path/to/new-private-demo-work \
  --out docs/media
```

每次使用新的 `--work` 目录，确保 CLI 真正创建导出结果。完整原始日志保存在工作目录 `raw-session.json`；公开日志会替换意外出现的配置路径，并记录替换次数。此次成功录制的路径替换计数为空，即命令输出原本就没有暴露配置路径。第一次制作尝试在最后读取构建状态时使用了错误字段名 `status`；修正为实际字段 `state` 后，从头重跑了本次展示的全部步骤。没有把失败输出改成成功输出。

## 复现回放视频

回放生成器只读取已捕获日志与 PNG，不运行 SDK、不联网、不读取密钥。依赖 Pillow、支持 `libx264` 的 FFmpeg，以及 [Noto Sans CJK SC](https://github.com/notofonts/noto-cjk/tree/main/Sans) / [JetBrains Mono](https://github.com/JetBrains/JetBrainsMono) 字体。两种字体均为 SIL Open Font License 1.1；字体文件未打包进仓库。

```sh
python docs/media/build_demo.py \
  --font /path/to/NotoSansCJKsc-Regular.otf \
  --mono-font /path/to/JetBrainsMono-Regular.ttf
```

使用 `--stills-only` 只生成封面、联系表、字幕和时间轴。画面直接写入 FFmpeg，不落地逐帧临时图片。[构建参数](intro-build.json) · [视频时间轴](intro-timeline.json) · [SRT](intro.zh-CN.srt) · [验证记录](intro-validation.json)

首页使用封面指向仓库 MP4 的普通链接，不假设 README 支持任意 `<video>` 标签；GitHub 官方建议使用 H.264 提高浏览器兼容性。[GitHub 附件文档](https://docs.github.com/en/get-started/writing-on-github/working-with-advanced-formatting/attaching-files)
