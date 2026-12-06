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

**当前已验证：版本对加载、原理图和 PCB 的文件/结构化数据访问、JSONL 导出。**
完整双模态图像仍缺少已验证的官方渲染运行时。原始 GIF 只覆盖部分 PCB，不能作为官方渲染的证明。
全量发布仍在进行。固定小样例包含 1 个工程、4 个版本、3 个文件/结构化状态版本对；**当前符合官方双模态图像标准的版本对为 0**。

## 1. 加载一条样本

需要 Python 3.11+、官方 `age` 可执行程序，以及单独取得的解密密钥。
在仓库根目录安装 SDK：

```sh
python -m pip install -e '.[training]'
```

```python
from pcbdata import load_dataset

data = load_dataset("preview", identity="/你的私密目录/密钥.txt", images="none")
sample = next(iter(data))

print(sample.before.revision_id, "->", sample.after.revision_id)
print(sample.before.schematics[0].file)       # 原理图页面的原始记录片段
print(sample.after.pcbs[0].data)              # PCB 的结构化状态
print(sample.after.project_file)             # 含符号、封装等库资源的完整原工程
```

`preview` 自动固定发布清单的版本与哈希，不需要手填存储路径。
`load_dataset` 按需下载、解密和校验文件。一个状态可能有多页原理图、多块 PCB，因此两类属性都是列表。
这里显式使用 `images="none"` 查看当前可用的文件/结构化状态。默认 `images="required"` 只返回两端所有页面及 PCB 均有官方渲染来源记录的样本；当前预览默认返回 0 条，可查看 `data.report`。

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

## 3. 读取图像

已有源预览可以这样读取，但它不保证覆盖所有文档：

```python
from pcbdata import load_dataset
from pcbdata.images import SourcePreviewImages

data = load_dataset("preview", identity="/你的私密目录/密钥.txt",
                    renderer=SourcePreviewImages(), images="available")
sample = next(iter(data))
doc = sample.before.pcbs[0]
print(doc.image_info)
if doc.image_info["status"] == "available":
    doc.image.save("before-pcb.png")
```

真实样例中，已有 GIF 对每个状态只覆盖 1 块 PCB，没有原理图图像。
完整图像可通过 `ImageManifest` 接入按“工程文件哈希 + 文档类型 + 文档 ID”绑定的渲染结果。
官方渲染器自动调用尚未通过验证，不能把这个接口声明为已经完成的原理图/PCB 重渲染。
详见[图像接口和样本契约](docs/README.zh-CN.md)。

拿到完整官方渲染清单后，训练入口是：

```python
from pcbdata.images import ImageManifest

data = load_dataset("preview", identity="/你的私密目录/密钥.txt",
                    renderer=ImageManifest("rendered/images.json"))
for sample in data:
    input_images = [doc.image for doc in sample.before.schematics + sample.before.pcbs]
    target_images = [doc.image for doc in sample.after.schematics + sample.after.pcbs]
    # 按你的模型进行图像预处理、记录编码和组批
print(data.report)
```

## 4. 导出训练格式

先导出两类文档的文件与结构化 JSON：

```sh
pcbdata export-pairs --release preview --identity /你的私密目录/密钥.txt --images none --out ./training-preview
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

有完整渲染清单后，严格导出双模态图像：

```sh
pcbdata export-pairs --release preview --identity /你的私密目录/密钥.txt --image-manifest ./rendered/images.json --images required --out ./training-with-images
```

缺图、渲染失败、非官方预览或渲染来源记录不完整时，排除整个版本对并写入 `exclusions.jsonl`，继续处理其余样本。
若全部被排除，`build.json` 标为 `empty`，命令退出码为 2，不生成 `samples.jsonl`；文件哈希不符等完整性错误则让构建失败。
模型训练时以 `before` 为输入、`after` 为监督目标，训练代码按模型选择记录编码、图像预处理和组批方式。

## 5. 使用全量数据与划分

全量 release 标记为 `complete` 后，使用同一个入口：

```python
data = load_dataset("20261206-v1", identity="/你的私密目录/密钥.txt", split="train",
                    renderer=ImageManifest("rendered/images.json"))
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
- [真实样例导出、严格筛选及安装包验证结果](validation/training-pairs-preview.json)
- ModelScope：[设计历史](https://modelscope.cn/datasets/Mask2X/pcb-design-history)、[工程资料](https://modelscope.cn/datasets/Mask2X/pcb-projects)、[辅助原件与发布索引](https://modelscope.cn/datasets/Mask2X/pcb-raw-materials)

原件、附件及已有来源/权利声明保留。训练视图是可重建的派生层，内容包仍加密存放，底层 manifest 负责定位和追溯。
