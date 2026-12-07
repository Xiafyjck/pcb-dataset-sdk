# PCB Dataset SDK

面向模型研究者，加载相邻设计版本，得到完整的工程状态转换：

```text
before                              after
+-- schematics[]  原理图页面         +-- schematics[]  原理图页面
|   +-- file / data / image          |   +-- file / data / image
`-- pcbs[]        PCB                `-- pcbs[]        PCB
    +-- file / data / image              +-- file / data / image

          (原理图, PCB)  ------>  (原理图, PCB)
```

**固定预览：1 个工程、4 个版本、3 个训练版本对，覆盖 28 份文档图像（17 张原理图、11 张 PCB）。**
原件与图像都以加密包存放在 ModelScope，SDK 用同一把本地密钥解密。官方嘉立创 EDA `4.1.126` 生成图像，记录客户端版本、字体、时区和文件哈希。
全量原件仍在分卷发布；全量渲染队列尚未接入。小样例通过不表示整批数据已经完成。

## 100 秒实际操作演示

[![播放实际 SDK 操作：读取版本对、保存真实原理图和 PCB、导出 JSONL](docs/media/intro-poster.png)](docs/media/pcb-dataset-intro.zh-CN.mp4)

[观看 / 下载视频（MP4）](docs/media/pcb-dataset-intro.zh-CN.mp4) · [真实命令与输出](docs/media/demo-transcript.txt) · [演示说明与样例署名](docs/media/README.md)

实际运行 `load_dataset`、查看父子关系和文档属性、保存并打开真实原理图 / PCB，再用 CLI 导出 3 行 JSONL 和资源文件。视频为真实执行日志回放及实际产物展示，非屏幕录制；使用已有缓存，所示耗时不代表首次或全量下载。密钥仍需私下领取。

## 1. 加载一条样本

需要 Python 3.11+、官方 `age` 可执行程序，以及单独取得的解密密钥。
在仓库根目录安装 SDK：

```sh
python -m pip install -e '.[training]'
```

```python
from pcbdata import load_dataset

data = load_dataset("preview", identity="/你的私密目录/密钥.txt")
sample = next(iter(data))

print(sample.before.revision_id, "->", sample.after.revision_id)
print(sample.before.schematics[0].file)       # 原理图页面的原始记录片段
print(sample.after.pcbs[0].data)              # PCB 的结构化状态
print(sample.after.project_file)             # 含符号、封装等库资源的完整原工程
sample.after.schematics[0].image.save("after-schematic.png")
sample.after.pcbs[0].image.save("after-pcb.png")
```

`preview` 自动固定发布清单的版本与哈希，不需要手填存储路径。
`load_dataset` 按需下载、解密和校验文件。一个状态可能有多页原理图、多块 PCB，因此两类属性都是列表。
默认 `images="required"` 只返回两端所有页面及 PCB 均有官方渲染来源记录的样本；`preview` 自动获取固定版本的加密图像包，不需要另外提供渲染清单。仅需文件/结构化状态时，传入 `images="none"`。

## 2. 一条样本里有什么

| 属性 | 含义 |
| --- | --- |
| `sample.before / sample.after` | 明确父子关系的前状态与后状态 |
| `state.schematics / state.pcbs` | 当前有效的原理图页面、PCB 文档 |
| `state.boards` | 原理图页面与 PCB 所属板的关联 |
| `state.project_file` | 原字节不变的完整 `.epro2` 工程 |
| `doc.id / title / board_id` | 文档标识、标题、所属板 |
| `doc.file` | 原字节保留的单文档 EPRU 记录片段；库上下文在完整工程中 |
| `doc.data / data_file` | 按原记录的时钟规则解析出的结构化状态及 JSON 文件 |
| `doc.image_info / image_file / image` | 图像状态、PNG 路径、Pillow RGB 图像；缺图时明确报错 |

配对按原始 `parent` 字段建立，不按文件名、保存时间或目录相邻关系猜测。
新增或删除页面/PCB 会反映在状态列表中；跨版本对齐应使用文档 ID 和板关系，不能直接按数组下标配对。

## 3. 用于模型训练

```python
for sample in data:
    input_images = [doc.image for doc in sample.before.schematics + sample.before.pcbs]
    target_images = [doc.image for doc in sample.after.schematics + sample.after.pcbs]
    input_records = [doc.data for doc in sample.before.schematics + sample.before.pcbs]
    target_records = [doc.data for doc in sample.after.schematics + sample.after.pcbs]
    # 按模型选择图像预处理、记录编码和组批方式
print(data.report)
```

`before` 是输入、`after` 是监督目标。原理图采用官方整页导出，宽度 1600；PCB 采用官方画布导出，实际尺寸随图记录。
只有图纸框的空电路页也保留标题栏；初始空 PCB 保留官方空画布。
图像是可追溯的派生视图，原始 `.epro2` 和文档记录始终保留。

已有自己的官方渲染结果时，可用 `renderer=ImageManifest("rendered/images.json")` 替换默认图像包。
`SourcePreviewImages()` 只用于查看原始 GIF，需显式选择 `images="available"`；它不满足严格训练图像条件。
详见[图像契约](docs/README.zh-CN.md)和[官方渲染工作器](cloud/rendering/README.md)。

## 4. 导出训练格式

一条命令导出原件、结构化 JSON 和官方图像：

```sh
pcbdata export-pairs --release preview --identity /你的私密目录/密钥.txt --out ./training-preview
```

```text
training-preview/
+-- samples.jsonl     每行一个 before -> after 样本
+-- projects/         完整工程原件
+-- documents/        原理图页面、PCB 的原始记录片段
+-- records/          解析后的文档状态 JSON
+-- images/           启用图像导出时的 PNG
+-- exclusions.jsonl  被排除版本对及具体文档、原因
`-- build.json        构建状态、筛选计数和固定数据版本
```

只需要文件与结构化 JSON 时，可显式关闭图像：

```sh
pcbdata export-pairs --release preview --identity /你的私密目录/密钥.txt --images none --out ./training-files
```

缺图、渲染失败、非官方预览或渲染来源记录不完整时，排除整个版本对并写入 `exclusions.jsonl`，继续处理其余样本。
若全部被排除，`build.json` 标为 `empty`，命令退出码为 2，不生成 `samples.jsonl`；文件哈希不符等完整性错误则让构建失败。
模型训练时以 `before` 为输入、`after` 为监督目标，训练代码按模型选择记录编码、图像预处理和组批方式。

## 5. 使用全量数据与划分

全量原件 release 标记为 `complete` 后，可先读取文件和结构化状态；原件发布完成不等于全量官方图像已经完成：

```python
data = load_dataset("20261206-v1", identity="/你的私密目录/密钥.txt", split="train",
                    images="none")
```

`train / validation / test` 按工程 ID 的固定哈希划分，目标比例 80/10/10。
同工程的所有版本对属于同一集合；这不等于已完成跨工程复制品、分叉工程的去泄漏检查。
小样例只有一个工程，请使用默认的 `split="all"`。

默认排除父版本未知/缺失、循环父关系、设计文件缺失或冲突、源数据明确标为非规范、任一端缺少原理图或 PCB 的样本。
遍历后可通过 `data.report` 查看筛选计数；原始文件仍可通过底层 `Dataset` 访问。
这是工程状态转换数据，原生逐次操作指令并非已提供的监督标签。

```text
公开 ModelScope 密文 + manifest
              |
              v  SDK 本地解密、校验
       原始工程与明确 parent 边
              |
              v  解析完整前/后状态 + 匹配官方渲染结果
       (SCH pages[], PCBs[]) -> (SCH pages[], PCBs[])
              |
              +-- 图像齐全、来源完整 --> samples.jsonl + assets
              `-- 缺图或来源不符     --> exclusions.jsonl

原始层始终完整保留，筛选只作用于训练视图。
```

## 文档与数据入口

- [样本契约、图像接口和质量规则](docs/README.zh-CN.md)
- [官方渲染实测、当前缺口及候选路线](docs/RENDERING.zh-CN.md)
- [底层存储与来源关系](docs/STORAGE.zh-CN.md)
- [发布流水线与运维说明](docs/ARCHIVE.md)
- [固定预览版本](releases/20261206-v1.preview.json)
- [官方图像及端到端样例验收](validation/official-rendered-preview.json)
- ModelScope：[设计历史](https://modelscope.cn/datasets/Mask2X/pcb-design-history)、[工程资料](https://modelscope.cn/datasets/Mask2X/pcb-projects)、[辅助原件与发布索引](https://modelscope.cn/datasets/Mask2X/pcb-raw-materials)

原件、附件及已有来源/权利声明保留。训练视图是可重建的派生层，内容包仍加密存放，底层 manifest 负责定位和追溯。
