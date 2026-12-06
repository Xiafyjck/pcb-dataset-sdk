# 官方渲染：验证结果与接入条件

截至 2026-12-07，**尚未得到通过验收的官方原理图 PNG 或 PCB PNG**。SDK 已实现图像读取、来源记录检查和缺图排除；官方批量渲染器仍待验证。本文只记录实际完成的调查，不把文档里的 API 当成已运行的功能。

## Bohrium 上已经做了什么

- 下载并核验官方 Linux 包 `lceda-pro-linux-x64-3.2.215.zip`，306,580,798 字节，SHA-256 为 `a81058c490dd41501d6b6f3f2b5e4191411090df236dc500fd86a519b93438e4`。
- 在现有 PCB GPU 任务中使用独立目录、普通用户和私有 Xvfb 启动客户端，保留 Electron 沙箱。没有停止主发布任务或改动原设计文件。
- 客户端包版本为 `3.2.215.975a0177`。`lceda-pro --help` 进入 GUI 启动路径，20 秒内没有返回文档描述的 CLI 帮助或 JSON。
- 包内顶层 `resources/app/cli.js` 只有 46 字节，内容是 strict-mode/source-map 占位。另一个 API 资源目录也有 `cli.js`，但不能仅凭同名文件认定存在桌面 CLI。
- Xvfb 已成功启动；剩余 GUI 日志仍有 GLX/EGL 和 D-Bus/GSettings 问题。尚未导入完整工程，也没有导出 PNG。

下载来源：[官方 Linux 安装包](https://image.lceda.cn/files/lceda-pro-linux-x64-3.2.215.zip)、[中文客户端版本历史](https://prodocs.lceda.cn/cn/faq/client-version/)。

`package.version=3.2.x` 与原设计中的 `editorVersion=4.1.78` 是不同的版本标签。不能由数字差异推断文件不兼容；当前限制的证据是实际 CLI 调用没有成功。

## 官方文档给出了什么

[CLI 指南](https://prodocs.easyeda.com/en/api/guide/cli.html)描述桌面程序中的 `open / invoke / doc / doctor` 和会话控制。
[AI CLI 指南](https://prodocs.easyeda.com/docs/cli-for-ai.md)说明其基于 Windows 客户端，示例使用 `C:/Program Files/easyeda-pro/easyeda-pro.exe`。本次查阅的指南没有明确承诺 Linux 支持，也没有声明仅支持 Windows。

因此，“换成 Windows 就能运行”仍需验证，不能由文档平台示例直接推出结论。

追加核查已只读提取官方 Windows `3.2.215.exe`（225,660,152 字节，SHA-256 `4fb08ac2353db0712b784cec94ede08bf1a3cbeb65d10c03e92a46d4b4fe8d22`），没有运行安装器。
其中 `app.js`、`cli.js`、`package.json`、`version.txt` 与上述 Linux 包逐字节相同，`cli.js` 也为 46 字节占位。
**仅切换到这个公开同版 Windows 包，没有证据能解决 CLI 缺口。需要实际包含已实现 CLI 的官方构建。**

另一个需要验证的点是文件导入：`open --path` 文档列举 `.eprj / .eprj2 / .eprj3 / .elib`，未列出本批 `.epro2`。
官方提供 [importProjectByProjectFile](https://prodocs.easyeda.com/en/api/reference/pro-api.sys_filemanager.importprojectbyprojectfile.html)，文档中的 `JLCEDA Pro` 文件类型和离线本地路径是导入候选；该接口标为 Beta，尚未在本批项目上实测。

## 路线与验收顺序

```text
已核验的原始 .epro2
          |
          v
可实际调用 CLI 的官方客户端
          |
          v
官方完整工程导入（含符号、封装等库）
          |
          v
工程树核对与原文档 ID 对应
          |
          +-- SCH_PAGE --> 打开、等待就绪 --> 官方原理图 PNG 导出
          `-- PCB      --> 打开、等待就绪 --> 固定视口/图层后官方截图
          |
          v
逐图验收 + 来源记录 --> ImageManifest --> 严格训练样本筛选
```

可继续验证的两条路线：

| 路线 | 已有依据 | 还缺什么 |
| --- | --- | --- |
| 官方 CLI 的 Windows x64 环境 | 官方指南以 Windows 为基准；公开 3.2.215 包的 CLI 入口仍是占位 | 确实实现 CLI 的官方构建；隔离 Windows 工作环境；验证 `.epro2` 完整导入 |
| Bohrium Linux 官方客户端 | 客户端与私有显示服务可以启动 | 实际具备 CLI 的官方 Linux build 或明确支持的扩展自动调用入口；完整图形运行时 |

现有 `pcblite_visual` 只能生成 PCB 的近似 SVG，没有原理图支持，不符合此数据集的官方渲染标准。

首个成功验收必须同时包括一张真实原理图和一张真实 PCB：PNG 可解码、尺寸符合配置、内容经实际查看；不能将加载页或空白画布当成成功。随后才扩展为每个版本的全部有效页面和 PCB。

每张图保留原工程 SHA-256、文档类型与 ID、客户端/编辑器版本、官方安装包哈希、实际 API、分辨率、图层和背景设置、PNG 哈希。导入产生的新 UUID 必须有可核查映射。

SDK 的 `provider="official-eda"` 是发布方提交的来源记录，字段和哈希校验不能替代真实运行日志与验收。当前没有创建任何真实官方渲染成功条目。详见[样本与图像契约](README.zh-CN.md)。
