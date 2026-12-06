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

当前代码正在进行云端样例验证。完整 SDK 下载、解密、按工程还原与辅助预览入口
将与首个可用发布版本一同提供。

## 来源权利

原始资料的来源、署名及已有权利声明随资料保留。此整理不重新授予第三方源材料许可。
