# 工程状态版本对：样本契约

用户入口与可运行代码在[主 README](../README.md)。这里说明训练样本本身。

## 训练单位

一条样本是同一工程中有明确父子关系的两次保存状态：

```text
sample
+-- sample_id / project_id / split
+-- before
|   +-- project_file
|   +-- schematics[] -> 原理图页面的 file / data / image
|   +-- pcbs[]       -> PCB 的 file / data / image
|   `-- boards[]     -> 原理图页面与 PCB 的板级关联
`-- after
    +-- project_file
    +-- schematics[] -> 原理图页面的 file / data / image
    +-- pcbs[]       -> PCB 的 file / data / image
    `-- boards[]     -> 原理图页面与 PCB 的板级关联
```

原理图以页面为文档单位，保留 `schematic_id`；原理图与 PCB 通过 `board_id` 关联。
一个工程可以有多个板和多页原理图。完整工程原件保留符号、封装、字体、图片等上下文。
`doc.file` 是该文档的原始 EPRU 记录片段，不能冒充可独立打开、已内嵌全部库资源的完整工程。

## 文件和结构化状态

`doc.file` 保留原记录字节。`doc.data` / `doc.data_file` 提供 `easyeda-v3-records/1` 格式：

```text
document_id
document_type       SCH_PAGE 或 PCB
metadata            标题、所属原理图/板等原始 META 字段
deleted             文档删除状态
records[]
  +-- header        原始记录 type / id / ticket 等
  +-- data          对象属性
  `-- client        来源文档块的 client
```

同一对象按更大的 `ticket` 取有效值；同票使用较小的 `client`。
同一时钟却有不同值会报错。文档与对象的删除记录在原件中保留，不混入当前有效状态。
依据是[官方 V3 文件格式说明](https://github.com/easyeda/easyeda-client-cli/blob/main/easyeda-format.md)。

## JSONL 格式

导出格式标识为 `pcb-state-transition/1`，每行一个样本。以下为字段结构示意：

```text
schema: pcb-state-transition/1
task: next_engineering_state
sample_id: 稳定样本标识
project_id: 原工程标识
split: train | validation | test
before / after:
  revision_id: 版本标识
  project_object_id: 完整原工程 SHA-256
  project_file: projects/<hash>.epro2
  schematics[] / pcbs[]:
    document_id / kind / title / board_id / schematic_id
    file: documents/<hash>.epru
    data_file: records/<hash>.json
    image:
      status: available | unavailable | not_requested
      path: images/<hash>.png          (可用时)
      sha256 / provider / renderer      (依据图像来源)
  boards[]: 板、原理图页面、PCB 的对应关系
provenance:
  release_id / catalog_revision
  parent_is_explicit: true
  before_observations / after_observations
```

所有资产路径相对 `samples.jsonl` 所在目录。
`images="none"` 时图像状态为 `not_requested`；`images="available"` 时缺图保留 `unavailable` 及原因。
`load_dataset` 与导出默认使用 `images="required"`，强制每端所有有效原理图页面、PCB 都有带官方渲染来源记录的图像。
`none` 与 `available` 模式不能称作完整双模态图像训练集。
缺图或渲染失败会排除整个版本对并继续处理，详细原因写入导出目录的 `exclusions.jsonl`。
没有合格样本时 `build.json.state="empty"`，不生成 `samples.jsonl`；CLI 返回 2。
文件哈希不符或非法图像等完整性错误会中止构建，标为 `failed`。
直接迭代可用 `data.iter_samples(on_exclusion=callback)` 流式接收排除记录，避免在内存中积累全量报告。

## 图像接口与官方渲染

图像接口通过 `image_for(state, document)` 获取资产信息。可用结果包含 `status="available"`、PNG 路径、SHA-256 和渲染来源。
`doc.image` 返回 Pillow RGB 图像；缺失时抛出 `ImageUnavailableError`。

目前有三种读取方式：

1. `PublishedImages`：SDK 从固定的发布引用自动下载加密图像包，使用本地数据集密钥解密；校验包、内部清单和逐张图像的哈希。`preview` 默认使用此方式。
2. `SourcePreviewImages`：读取原始 GIF。必须由原始帧清单明确匹配版本、工程文件哈希和文档 ID。
   用 JSON Pointer 的数组位置定位帧，不把保存序号猜成 GIF 帧号；帧数或哈希不一致会报错。
3. `ImageManifest`：接入已有的完整渲染结果。按工程原件哈希、文档类型、文档 ID 精确绑定，并校验图像哈希。

真实固定样例的三个版本对已核验：状态由 1 页原理图/1 块 PCB 演变到 6 页原理图/4 块 PCB。
固定预览已由官方客户端 `4.1.126` 生成 28 份文档图像，三个版本对两端均具备全部有效文档的图像。
原理图使用整页导出，宽度 1600，并保留图纸框和标题栏；多页 ZIP 按官方原理图名、页名唯一对应回文档 UUID。
采用 Noto CJK 字体，时区固定为与该样例原始日期一致的 `Asia/Shanghai`。具体版本、方法、参数和像素检查随图记录。
已有 GIF 每个状态只覆盖 1 块 PCB、没有原理图，只作为辅助预览；不能仅凭 GIF 存在认定其来自官方 EDA。
全量渲染覆盖范围尚未完成，不能用小样例的覆盖率推断整批数据。

渲染清单结构：

```json
{
  "schema": "pcb-rendered-images/1",
  "images": [{
    "project_object_id": "完整epro2的SHA256",
    "kind": "schematic",
    "document_id": "具体页面的ID",
    "provider": "official-eda",
    "path": "relative/path/to/image.png",
    "sha256": "PNG字节哈希",
    "renderer": {
      "name": "lceda-pro",
      "version": "实际客户端版本",
      "distribution_sha256": "实际官方安装包的64位SHA256"
    },
    "render": {
      "status": "success",
      "method": "实际官方CLI或扩展API调用方式",
      "settings": {"width": 1400}
    }
  }]
}
```

PCB 使用 `kind="pcb"`；当前认可的客户端名称为 `lceda-pro`、`easyeda-pro`。
图像路径必须在清单所在目录中，PNG 可解码且哈希匹配。缺失资产、无条目或 `status="failed"` 均视为不可用。
SDK 校验的是发布方记录的字段、状态绑定和资产完整性；这些字段本身不能证明渲染过程真实发生。
发布方还须保存实际调用日志、官方安装包来源与哈希并核查输出，不能给近似渲染器填一份官方标签来通过筛选。
仅使用项目标题、文档名或时间戳匹配图像是不够的。

## 配对与数据划分

- 只使用明确 `parent` 边，不制造操作标签或顺序边。
- 排除父版本缺失、父关系冲突或循环、设计文件缺失或冲突、源数据明确标为非规范的端点。
- 默认要求前后状态均有有效原理图页面及 PCB。
- 重复保存但字节相同的有效版本对保留；原件存储可去重。
- 以整个工程作为 split 分组，固定哈希目标比例为 train/validation/test = 80/10/10；并非强行平衡样本数量。
- 尚未完成跨工程复制品和分叉工程的泄漏检查，不能声称已彻底去泄漏。

训练代码可直接使用图像，也可读取结构化记录构造图、序列或其他模型输入。
tokenization、图像尺寸和组批方法属于模型配置；样本契约负责明确输入、目标、模态及来源。

底层包组织、密钥和 manifest 定位说明见[存储与来源文档](STORAGE.zh-CN.md)。
