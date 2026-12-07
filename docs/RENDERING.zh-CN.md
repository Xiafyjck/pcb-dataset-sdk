# 官方渲染与验收

固定预览采用官方 Linux 客户端 **4.1.126.e878aa07**，覆盖 4 个版本的 **28 份有效文档：17 张原理图、11 张 PCB**。原始 `.epro2` 保持原字节，编辑器操作的是完整导入的副本。图像按原工程 SHA-256、文档类型和文档 ID 绑定到训练样本。

全量原件发布和全量渲染仍未完成。预览的覆盖率不能推算为整个数据集的覆盖率。实际发布引用与端到端验收见[验收记录](../validation/official-rendered-preview.json)。

## 运行时

- [官方 Linux 安装包](https://image.lceda.cn/files/lceda-pro-linux-x64-4.1.126.zip)，327,371,924 字节；SHA-256 `0ccfe1ba4f23b4dd8359ab51506cb1b51953660075cdb5ec8d5f2ebf582412b5`。
- [官方 V4.1 更新说明](https://prodocs.lceda.cn/cn/release-note/v4.1.x/)与[更新记录](https://prodocs.lceda.cn/cn/faq/update-record/)确认版本分支。实际 `--help`、`doctor`、`open`、`invoke` 均已运行。
- Bohrium 上使用独立目录、普通用户、带认证的 Xvfb，保留 Electron 沙箱。没有修改官方客户端程序。
- 私有字体包 `fonts-noto-cjk 1:20230817+repack1-3`，避免中文显示为缺字方框。
- 此样例固定 `TZ=Asia/Shanghai`，并在每个编辑器会话中检查实际时区。

此前探测的 3.2.215 Linux/Windows 包没有实际 CLI 入口；旧客户端历史页未列出新的 V4.1 分支。该结论不能推广到所有官方构建，新版 4.1.126 已通过实际验证。

## 从原件到图像

```text
原始 .epro2 的字节与哈希
          |
          v
官方 importProjectByProjectFile 完整导入副本
          |
          v
官方工程树 <--> SDK 原始文档集合（逐 ID 核对）
          |
          +-- 原理图 --> 打开、激活、等待就绪与一致性
          |                 |
          |                 v
          |             官方整页 PNG / 多页 ZIP
          |                 |
          |                 v
          |             按原理图名、页名唯一绑定回 UUID
          |
          `-- PCB ----> 指定标签页、等待就绪、记录视口与图层
                            |
                            v
                        官方画布 PNG
          |
          v
哈希/解码/覆盖/实际视觉验收
          |
          v
加密图像包 --> SDK 本地解密 --> 严格训练版本对
```

安装版本的 `open --path` 未列出 `.epro2`。工作器先用官方 [importProjectByProjectFile](https://prodocs.easyeda.com/en/api/reference/pro-api.sys_filemanager.importprojectbyprojectfile.html) 导入完整工程，再打开导入后的本地项目。四个状态的有效文档 ID 均保留一致；导入后工程自身的新 UUID 单独记录。

可复用命令与客户端配置见[渲染工作器](../cloud/rendering/README.md)。工作器仅关闭自己创建的会话，尚未实现全量分布式队列或断点续渲染。

## 原理图的关键规则

1. `waitForDocumentReady` 后，还要等待 `sch_Document.waitForAllDocsConsistent` 并检查 `ok`。仅有 CLI `ok:true` 或非空文件，不代表画布内容完整。[官方 CLI 指南](https://prodocs.easyeda.com/docs/cli-for-ai.md)
2. 使用 `sch_ManufactureData.getPngFile` 整页导出，宽度 1600。区域渲染不能作为主图：本样例有 4 页只有图纸框，区域导出会丢掉图框与标题栏。
3. 多页原理图可能返回 ZIP。必须检查实际文件类型，并将每个成员按官方原理图名、页名唯一映射回已核验的 UUID；不按 ZIP 顺序猜页号，不把整个 ZIP 当 PNG。
4. 空电路页仍保留官方图纸框；空 PCB 仍保留官方空画布，不填入近似设计。

## 字体与时区

缺少中文字库时，部分标题栏文字会显示为方框。本预览安装 Noto CJK 后重开客户端，并实际检查电路页、A3/A4 图框页及 PCB 的中文。

日期字段也会受官方客户端运行时影响。首版 A4 原始日期为 `2025-11-25`，对应时间戳在 UTC 下是 `2025-11-24 20:32:28`，在上海时区是 `2025-11-25 04:32:28`。UTC 导出曾显示前一天，固定上海时区后已与原始日期一致。

渲染结果是官方客户端生成的派生视图，并非原文件的像素副本。客户端版本、安装包哈希、字体、时区、实际 API、图像分辨率、视口、图层和 PNG 哈希均随图保存；原始工程及原始属性仍是无损保留的来源。

`provider="official-eda"` 是发布方的来源记录。SDK 校验字段、状态绑定与资产完整性，不能凭一份标签证明真实渲染；发布方还需保留调用日志并核验图像。
