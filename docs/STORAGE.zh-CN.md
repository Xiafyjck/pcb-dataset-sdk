> 本文说明底层归档与发布。研究者请先使用[训练样本入口](../README.md)。

# PCB 数据集：已经做了什么，如何使用

本项目把 PCB 设计保存快照、工程资料和辅助原始资料整理为 ModelScope 加密数据集。
原始文件字节保留，工程、版本、来源和存储位置由公开 manifest 关联；Python SDK 和命令行负责查询、下载及本机解密。

## 当前交付与限制

| 内容 | 已实现的交付 |
| --- | --- |
| 数据发布 | Bohrium 从 Wenyon 读取固定版本的分卷，核对原卷哈希，完整解密，登记文件和关系，去重存储、重新加密并上传；上传后完整回读校验 |
| Python SDK | 列工程、读取版本及其来源记录、按对象或设计版本下载并解密 |
| 命令行 | `pcbdata list / history / fetch / object / view` |
| 可视化 | 本地 HTML 页面：展示交付中已有的 GIF，以及版本、父版本、保存时间、来源记录数的表格 |
| 可用样例 | 一个工程“量子存储 硬盘盒”，四个设计版本；下载、解密和原始字节哈希比对已通过 |
| 全量发布 | 仍在运行，目标是原始索引中的全部 702 个分卷；最终状态以发布清单的 `state` 为准 |

目前的可视化属于轻量预览。它复用原始 GIF，没有实现 CAD 重渲染、几何差异对比或逐次点击操作回放，也没有部署在线可视化网站。
交付中的“轨迹”主要是保存快照及其版本关系，不能当作原生编辑操作日志。

**已经上传的分卷，会先获得各自的 manifest 和完成标记；SDK 工程总目录目前仍固定在一个工程的预览快照。**
全量处理结束后才生成最终工程目录、对象目录与质量汇总。看到远端包数增加，不代表预览目录已包含所有工程。

## 三个数据集怎么分

| ModelScope 数据集 | 主要内容 |
| --- | --- |
| [Mask2X/pcb-design-history](https://modelscope.cn/datasets/Mask2X/pcb-design-history) | 设计历史原件、原始版本清单、GIF 与帧映射等历史交付文件 |
| [Mask2X/pcb-projects](https://modelscope.cn/datasets/Mask2X/pcb-projects) | 普通工程资料和共享 `assets/` 资源；附件按普通文件保存 |
| [Mask2X/pcb-raw-materials](https://modelscope.cn/datasets/Mask2X/pcb-raw-materials) | 文章、评论和其余辅助原件；同时存放三个主题共用的公开索引与发布清单 |

主题是存储分区，关系由 manifest 记录。共享 `assets/` 当前统一放在工程资料库，其中也可能有文章引用的资源。
相同内容只保留一个文件对象时，其他主题通过对象位置引用它；原始出现记录仍全部保留。
具体分类规则可查看 [`theme_for`](../src/pcbdata/relations.py)。

## 工程、版本、文件之间的关系

下面是逻辑关系的纯文本图，节点的中文含义见图下说明：

```text
Project
  |
  +--> Revision -- parent (when recorded) --> Parent revision
  |      |
  |      v
  +--> File occurrence <---- Source volume + original path
             |
             v
       Content object (SHA-256)
             |
             v
       Public manifest locator
       (repository + commit + shard path + member path)
             |
             v
       age-encrypted shard on ModelScope
```

- **工程**：一个设计项目。优先使用原记录中的工程标识；不把八位 case 标签猜成 UUID 前缀。
- **设计版本**：工程的一次保存记录。同一版本可以在不同分卷中出现多次，SDK 保留这些来源观察。
- **父版本**：只采用原资料明确给出的 `parent`。缺失字段表示未知，不按列表相邻关系补造父子边。
- **文件出现记录**：一个文件在某个来源分卷、某条原路径上的出现，保留来源、哈希、大小和 tar 元数据。
- **文件对象**：按原始字节 SHA-256 标识的内容。两个版本即使字节相同，版本记录和文件出现记录也不会合并消失。
- **存储位置**：对象在哪个 ModelScope 仓库、哪个固定提交、哪个密文包、包内哪个成员。

例如，两个版本引用同一份字节内容，可以只存一份对象，但仍保留两条版本记录及对应的文件出现记录。
没有版本证据的附件只关联工程，不自动分配给每个版本。

Wenyon 数据集版本、原设计保存版本、ModelScope 发布提交，是三个不同层次的版本标识。

## 远端目录是什么样

三个主题库都可能包含自己的密文包和提交回读记录：

```text
runs/20261206-v1/
+-- shards/<包ID>.tar.age
`-- seals/<来源分卷ID>-<主题>.json
```

公共控制文件集中在 `pcb-raw-materials`：

```text
releases/20261206-v1.json             发布入口，包含状态和固定目录版本
latest.json                         仅全量完成后发布
runs/20261206-v1/
+-- volumes/<来源分卷ID>.json.gz      每个分卷的文件、对象位置、关系和异常记录
+-- completed/<来源分卷ID>.json      该分卷通过发布校验的标记
+-- catalog-receipt.json             目录文件的大小与 SHA-256
`-- catalog/
    +-- entities.json                工程/文章摘要目录
    +-- entities/<前缀>/<实体键>.json 单个实体的文件出现记录和来源事实
    +-- objects/<前缀>.jsonl          文件对象 -> 密文包位置
    +-- sources.json                 已完成来源分卷清单
    `-- quality.json                 关系冲突、未解析身份、缺失引用等汇总
```

包内使用 `objects/<原文件SHA-256>` 保存原始字节。一个包可以包含多个工程或版本的文件，工程目录通过 manifest 还原关联。
包按约 512 MiB 原始对象大小分组；当前内容容器为 **tar → age**，没有额外外层压缩，分卷 manifest 使用 gzip。

关键 manifest 字段如下：

| 记录 | 关键字段 |
| --- | --- |
| 来源 | `dataset`, `version`, `path`, `sha256`, `bytes` |
| 文件出现 | `occurrence_id`, `source_id`, `source_path`, `object_id`, `tar_metadata` |
| 关系事实 | `kind`, `entity_id`, `metadata_object`, `metadata_path`, `json_pointer`, `data` |
| 对象位置 | `repo_id`, `revision`, `path`, `cipher_sha256`, `cipher_bytes`, `member_path`, `object_bytes` |

关系事实可以追溯到原始 JSON 的文件对象与 JSON Pointer。标准化视图不替代原始元数据文件。

## 先跑固定的小样例

需要 Python 3.11+、SDK 的 hub 依赖，以及已验证使用的官方 `age` 1.4.0。
先克隆本仓库，在仓库根目录安装：

```sh
python -m pip install -e '.[hub]'
```

样例的发布版本与清单哈希固定在 [`releases/20261206-v1.preview.json`](../releases/20261206-v1.preview.json)。
以下查询仅需公开元数据，实际下载内容时才需要本地解密密钥：

```sh
pcbdata list --release 20261206-v1 \
  --release-revision 9eccb93266b431da35546910fe6009fe4306b303 \
  --allow-incomplete

pcbdata history 53b750d85ef1420ab881e06197189674 \
  --release-revision 9eccb93266b431da35546910fe6009fe4306b303 \
  --allow-incomplete

pcbdata view 53b750d85ef1420ab881e06197189674 \
  --release-revision 9eccb93266b431da35546910fe6009fe4306b303 \
  --allow-incomplete --identity /你的私密目录/密钥.txt --out ./preview
```

最后一条命令生成 `preview/index.html` 和本地 GIF，使用浏览器打开该 HTML 即可。
GIF 来自原始交付；示例的第一帧是空白初始状态，后续帧展示保存状态。

Python 示例还可以核对独立保存的发布清单哈希：

```python
import json
from pathlib import Path
from pcbdata import Dataset

lock = json.loads(Path("releases/20261206-v1.preview.json").read_text())
dataset = Dataset(
    lock["release_id"],
    release_revision=lock["revision"],
    expected_release_sha256=lock["sha256"],
    allow_incomplete=True,
    identity="/你的私密目录/密钥.txt",
)
project = dataset.entities()[0]
history = dataset.history(project["id"])
dataset.fetch_revision(project["id"], history[-1]["version"], "./design.epro2")
dataset.view(project["id"], "./preview")
```

全量 release 标记为 `complete` 后，可以用默认发布入口查询完整目录；SDK 默认拒绝把 `building` 当作完整发布打开。

## 验证到了什么程度

已完成四类源分卷抽样验证，共 2,367 个原始文件；固定小样例的四份设计文件完成了远端下载、解密和原始字节哈希比对。
验收明细见 [`validation/small-sample-roundtrip.json`](../validation/small-sample-roundtrip.json)。
这份早期记录核验了 HTML 结构与本地图片引用，未声称完成浏览器画面的可视化验收。

每个正式分卷只有在全部对象、分卷 manifest 和完成标记上传后回读通过，才计入完成进度。
这些校验保证交付文件的保留和传输完整性，不意味着原站点本来就没有历史缺件或异常。

代码入口：[`client.py`](../src/pcbdata/client.py)、[`relations.py`](../src/pcbdata/relations.py)、
[`catalog.py`](../src/pcbdata/catalog.py)、[`publisher.py`](../src/pcbdata/publisher.py)。
