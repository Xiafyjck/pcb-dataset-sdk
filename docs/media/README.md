# GitHub 首页介绍视频

[观看 / 下载 MP4](pcb-dataset-intro.zh-CN.mp4) · [中文字幕](intro.zh-CN.srt) · [八镜头预览](intro-contact-sheet.jpg)

70 秒，1280 × 720，24 fps，H.264 / yuv420p，静音，中文字幕已嵌入画面。介绍固定 `preview` 的使用流程，不包含动态全量发布进度。

本片只有代码、字段和泛化流程示意。没有使用解密后的设计图片、原件或密钥，也没有把示意画面当作真实 EDA 渲染结果。

## 文字脚本

| 时间 | 画面 | 字幕 |
| --- | --- | --- |
| 00:00–00:07 | 工程状态转换；`before -> after` | 面向模型研究者：学习完整工程从前状态到后状态的变化。 |
| 00:07–00:16 | 4 个保存版本、3 个明确父子版本对 | 按原始 parent 配对保存快照，不把保存历史当作逐步操作指令。 |
| 00:16–00:27 | 安装 SDK，`load_dataset("preview", identity="/path/to/key.txt")` | 先安装 Python SDK，再用本地密钥加载固定预览。 |
| 00:27–00:37 | 两端都有 `schematics[]` / `pcbs[]`，每文档有 `file / data / image` | 原理图可以有多页，PCB 可以有多块；每份文档都有文件、数据与图像接口。 |
| 00:37–00:46 | 官方 EDA 来源；固定预览 28 份文档：17 原理图 + 11 PCB | 固定预览已覆盖 28 份文档；严格模式下，缺图版本对会被排除并记录原因。 |
| 00:46–00:56 | `pcbdata export-pairs`；JSONL、资源文件与排除报告 | 一行 JSONL 对应一个前后状态对；模型侧自行选择编码、图像处理和组批。 |
| 00:56–01:04 | GitHub 公开 SDK；ModelScope 密文；本机密钥解密 | SDK 公开，内容加密存放；向维护者私下领取一次密钥，无需资格审核。 |
| 01:04–01:10 | 从 `preview` 开始，阅读 README | 先运行 preview，再连接你的训练流程。完整用法与数据入口见 README。 |

图像覆盖数字按四个版本中的文档计数；28 份文档对应 17 张去重 PNG。固定预览的通过不代表整批原件或全量官方图像已经完成。原始文件和来源关系保持不变，训练视图筛选不删除原件。

## 复现

使用 Python 3.11+、Pillow 与支持 `libx264` 的 FFmpeg。生成器不读取数据集、不调用 SDK、不访问密钥，也不访问网络。

字体采用 [Noto Sans CJK SC](https://github.com/notofonts/noto-cjk/tree/main/Sans) 与 [JetBrains Mono](https://github.com/JetBrains/JetBrainsMono)，均使用 SIL Open Font License 1.1。字体文件没有打包进本仓库。可从各自官方仓库取得 `NotoSansCJKsc-Regular.otf` 和 `JetBrainsMono-Regular.ttf`，然后在仓库根目录运行：

```sh
python -m pip install Pillow
python docs/media/build_intro.py \
  --font /path/to/NotoSansCJKsc-Regular.otf \
  --mono-font /path/to/JetBrainsMono-Regular.ttf
```

`--stills-only` 只生成封面、镜头总览、时间轴和字幕。视频按帧直接写入 FFmpeg，不落地大量中间帧；本次生成参数和字体哈希见 [intro-build.json](intro-build.json)。

本次成片为 1,139,712 字节，封面为 67,354 字节。FFprobe 确认时长 70 秒、1,680 帧；全片解码无错误，`moov` 位于视频数据之前以支持尽早播放。已检查全部镜头静帧及从 MP4 解码的代码页、资源页。[验证记录](intro-validation.json)

## GitHub 展示方式

首页采用普通 Markdown 图片链接：封面指向仓库中的 MP4。点击后可查看视频文件页面或下载播放；不依赖 README 对任意 `<video>` 标签的支持。

GitHub 官方附件文档建议 H.264 以获得较好的浏览器兼容性，并列出了不同账号计划的附件大小限制；本片小于 10 MB。[GitHub 附件文档](https://docs.github.com/en/get-started/writing-on-github/working-with-advanced-formatting/attaching-files)

如果之后需要 GitHub 托管的内嵌播放器，可使用平台附件上传产生的链接；官方 CLI 文档描述了在 issue / PR / 评论中上传和嵌入视频的方式。本次没有为获取附件链接而创建帖子或评论。[GitHub CLI 附件文档](https://docs.github.com/en/github-cli/github-cli/attaching-files-with-github-cli)
