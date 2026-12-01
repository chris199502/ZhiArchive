# Firefox 增量归档

本机已用 mamba 创建 `zhiarchive`（Python 3.12），并安装项目依赖与 Playwright Firefox。
Windows 不安装仅支持 Unix 的可选 `uvloop`。

在仓库目录运行：

```powershell
mamba run -n zhiarchive python -m archive.export_profile azhu-di
```

首次运行如果没有登录状态，会打开 Firefox 等待登录。状态保存在被 Git 忽略的
`states/zhihu.state.json` 中，不应分享或提交。没有登录或网站拒绝访问时会停止，
不会绕过验证码或访问限制。

结果在 `results/azhu-di/`，打开 `index.html` 浏览完整时间线。回答、文章和想法
各有独立目录和索引，每条内容按 `类型/年/月/发布时间_ID/` 存放：

- `content.html`、`content.md`：全文和图片链接。
- `media/`：已下载的图片和想法视频（MP4，选择列表提供的最高分辨率）。
- `raw.json`：知乎返回的原始内容。
- `info.json`：来源、发布时间、更新时间、下载时间和完成状态。

发布时间及更新时间均转为北京时间（UTC+08:00），缺失的发布时间放入“时间未知”。
文件夹只使用稳定 ID 和发布时间，标题变更不会新建重复归档；标题显示在索引和正文中。

再次执行相同命令即增量更新：重新核对三类列表，按类型和 ID 去重，只重新生成正文、
标题或编辑时间变化的条目。已完成且文件齐全的条目跳过，缺失文件和失败图片自动补抓。
视频地址临时签名的变化不会触发重复下载。原图返回 404 时，仅尝试正文已有的预览图，
并把替代情况记入 `info.json` 的 `media_fallbacks`，不把预览图冒充原图。
暂时不可见的旧内容保留在本地，不自动删除。该命令应一次只运行一个实例。

`manifest.json` 保存增量状态，`raw/` 保存每页列表，`last-run.json` 和 `runs/` 保存
每次运行的数量核对与错误。页尾标记和总数必须一致才算完成；数量不一致、未到页尾或
图片失败会返回非零退出码，不会冒充全部完成。统计数量可能包含当前账号不可见的内容，
这类差异会留在报告中。导出的是运行时可访问的当前版本，不包含历史修订或评论。

网站访问受限时，可以离线整理已缓存的正文（未下载的图片仍标记待补抓）：

```powershell
mamba run -n zhiarchive python -m archive.export_profile azhu-di --offline
```

限制解除后运行普通命令继续即可。离线模式不会访问知乎或图片服务器。
