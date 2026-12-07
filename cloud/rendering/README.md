# 官方客户端渲染工作器

该工作器调用嘉立创 EDA 官方 CLI，完整导入 `.epro2` 副本，逐状态核对官方工程树与原始文档 ID，然后生成 SDK 使用的 `pcb-rendered-images/1` 清单。原件不会交给编辑器原地保存。

已实测的运行时为 Linux `4.1.126.e878aa07`，普通用户、带认证 Xvfb、保留 Electron 沙箱。先准备可正常运行 `doctor` 的客户端，及对应的 Python SDK 和 Pillow。此样例的原始日期采用 Asia/Shanghai，运行客户端时固定同一时区；UTC 会使跨日时间戳的标题栏日期提前一天。客户端已有会话时须先关闭自己的会话并重启自己的客户端，使时区与新字体生效。字体包为 Ubuntu `fonts-noto-cjk 1:20230817+repack1-3`；不完整字体会使中文显示成方框。

客户端配置 JSON：

```json
{
  "executable": "/absolute/path/to/lceda-pro",
  "prefix": ["env", "TZ=Asia/Shanghai"],
  "timezone": "Asia/Shanghai",
  "font_package": "fonts-noto-cjk 1:20230817+repack1-3",
  "client_package_version": "4.1.126.e878aa07",
  "official_distribution_sha256": "0ccfe1ba4f23b4dd8359ab51506cb1b51953660075cdb5ec8d5f2ebf582412b5"
}
```

`prefix` 是可选的进程参数数组，可指定 `runuser` 和私有运行时环境；不包含密钥。配置中的版本、安装包哈希应与实际使用的客户端一致。

```sh
python cloud/rendering/render_projects.py \
  --client-config /private/client.json \
  --sources-dir /private/original-projects \
  --work-dir /private/new-render-work \
  --out-dir /private/new-render-results
```

云端控制器与 EDA 运行用户不同的时候，用 `--worker-user ubuntu` 设置新建中间文件的归属。每次使用新的工作与输出目录，避免覆盖已生成结果。

- 原理图使用官方整页 PNG 导出，宽度 1600；先等待文档就绪及 `waitForAllDocsConsistent`。多页 ZIP 的每个 PNG 都按官方工程树中的原理图名、页面名唯一匹配回 UUID，无法唯一绑定时停止。
- PCB 使用指定文档标签页的官方画布导出，记录视口、图层、实际分辨率和哈希。
- 只有图纸框的页面仍须保留图框和标题栏。区域渲染会漏掉这些内容，所以不用于原理图主图。
- 输出包含 `images.json`、原图、导入/调用日志、状态对应表及像素检查。正式发布前还需实际查看图像并核验字体、文档对应和覆盖范围；文件能解码本身不构成视觉验收。
- 该脚本逐项目执行并关闭自己创建的会话。尚未实现全量分布式队列、断点续渲染或自动上传。

图片与完整清单包含设计内容，应使用数据集发布密钥对应的公钥加密后再上传。GitHub 只提交代码与验收统计。
