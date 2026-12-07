---
license: other
---

# PCB 设计历史

**状态：发布准备中。尚未声明全量数据清洗或验证完成。**

工程的设计版本原件、父版本记录、原始版本清单、GIF 与帧映射。

文件内容以 age 加密包发布，密钥由数据集维护者通过独立渠道交付。公开 manifest
记录工程、版本、来源、文件哈希和包内位置。附件不进一步建模；相同文件内容可以
共享存储，但每条出现记录和版本关系均保留。

统一工具与方案：https://github.com/Xiafyjck/pcb-dataset-sdk

关联数据集：

- https://modelscope.cn/datasets/Mask2X/pcb-design-history
- https://modelscope.cn/datasets/Mask2X/pcb-projects
- https://modelscope.cn/datasets/Mask2X/pcb-raw-materials

## 来源与完整性

本批交付索引共 702 个加密分卷、84 个 Wenyon 数据集版本，共
1,357,180,467,070 字节。此数量是原始交付规模，不是本仓库已发布或去重后的规模。
源设计保存版本与数据集发布版本是不同概念。部分历史、附件及元数据存在缺失，
质量标记和原始证据将随发布保留。最终计数以完成发布的清单为准。

## 使用

SDK 0.3.0 已验证固定预览：1 个工程、4 个版本、3 个相邻父子版本对，配套 28 份官方文档图像（17 张原理图、11 张 PCB）。原件和图像均加密保存，使用同一把本地密钥解密。此预览不代表全量原件或全量图像已经完成。

安装与完整用法见 [GitHub README](https://github.com/Xiafyjck/pcb-dataset-sdk#readme)。

```python
from pcbdata import load_dataset

data = load_dataset("preview", identity="/path/to/private-key.txt")
sample = next(iter(data))
schematic = sample.after.schematics[0]
pcb = sample.after.pcbs[0]
# 两类文档均可访问 .file / .data / .image_file / .image
```

训练单位是 `(原理图页面[], PCB[]) -> (原理图页面[], PCB[])`，只采用明确 parent 关系。`pcbdata export-pairs` 可导出含原件、结构化记录和图像的 JSONL；缺失必需官方图像的版本对会排除并记录原因。

[固定版本及图像包引用](https://github.com/Xiafyjck/pcb-dataset-sdk/blob/main/releases/20261206-v1.preview.json) · [官方图像验收](https://github.com/Xiafyjck/pcb-dataset-sdk/blob/main/validation/official-rendered-preview.json)

## 来源权利

原始资料的来源、署名及已有权利声明随资料保留。此整理不重新授予第三方源材料许可。
