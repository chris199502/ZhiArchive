# Cloudflare 阅读站点

站点使用本仓库 `site/` 内的 Astro + Fuwari 主题，部署为纯静态页面。
项目为 `shouzhuo-archive`，R2 桶为 `shouzhuo-media`，配置位于 `site/cloudflare.json`。

| 内容 | 位置 |
| --- | --- |
| 阅读网站 | https://note.sensor.dpdns.org/ |
| Pages 默认域名 | https://shouzhuo-archive.pages.dev/ |
| 图片、视频 | https://media.note.sensor.dpdns.org/media/… |
| 本地原始归档 | `results/azhu-di/` |
| 本地想法标题 | `results/azhu-di/site-titles.json` |
| 本地媒体上传清单 | `results/azhu-di/site-media.json` |

2026-12-01 首次部署已通过 Firefox 验收：三个分类数量、精确时间排序（同时使用美国
时区检查日期）、中文搜索、长文、图片、3 个视频元数据与 Range 206、手机布局均正常。
1070 个 R2 文件已核对大小和 MD5，重复同步待上传数为 0；425 个 Pages 资产再次检查
全部跳过。用于首次传输的临时 Worker 已删除，网站运行不依赖它。

mega 不运行此站点，也不保存这份原始归档。原先的 Memos 反向代理和 `/srv/memos`
已清理。旧 R2 `note` 桶由用户自行处理，本流程不访问它。

## 每次增量同步

在仓库根目录 PowerShell 执行。Python 使用已有的 `zhiarchive` mamba 环境，前端需要
Node.js 22.12+ 和 pnpm 10。首次先安装 Firefox；下载说明见 README。

```powershell
# 1. 增量下载；网站发布也可以只使用现有本地归档。
mamba run -n zhiarchive python -m archive.export_profile azhu-di
if ($LASTEXITCODE -ne 0) { throw '下载未完整完成，请检查 last-run.json' }

# 2. 生成阅读正文及媒体清单，不修改原始正文和媒体。
mamba run -n zhiarchive python -m archive.site_export results/azhu-di --site site --media-base https://media.note.sensor.dpdns.org
if ($LASTEXITCODE -ne 0) { throw '导出失败' }

# 3. 构建全站和中文搜索索引。
pnpm --dir site install --frozen-lockfile
if ($LASTEXITCODE -ne 0) { throw '依赖安装失败' }
pnpm --dir site build
if ($LASTEXITCODE -ne 0) { throw '构建失败' }

# 4. 使用仅在当前 PowerShell 进程内设置的 API Token 发布。
mamba run -n zhiarchive python -m archive.site_publish results/azhu-di --site site
if ($LASTEXITCODE -ne 0) { throw '发布未完成，修复后重跑可续传' }
```

发布命令使用 `CLOUDFLARE_API_TOKEN` 环境变量。在 Cloudflare 控制台创建限定到当前
账户的令牌，授予 **Cloudflare Pages Edit** 和 **Workers R2 Storage Write**。
后续发布不需要 DNS 权限。不要把令牌写入配置、脚本、文档或提交到 Git。
PowerShell 7 可在发布前交互输入，并在完成后移除环境变量：

```powershell
$env:CLOUDFLARE_API_TOKEN = Read-Host 'Cloudflare API Token' -MaskInput
# 执行上面的发布命令
Remove-Item Env:CLOUDFLARE_API_TOKEN
```

本次首次部署由已授权的 Cloudflare MCP 完成。后续也可以使用 MCP 调用相同的官方
R2 对象接口与 Pages Direct Upload 接口；本地发布命令不依赖 Codex 的 OAuth 凭据。
发布返回部署 ID 与 URL；可在 Pages 控制台确认生产部署成功后访问自定义域名。

## 增量与时间线

- 文章 URL 由类型和稳定 ID 生成，标题变化不会产生重复页面。
- 文章、回答保留原题；想法优先使用 `site-titles.json` 的人工标题，新增想法没有覆盖
  标题时从原文首句截取最多 24 个字符。可以在发布前编辑覆盖标题（最多 32 字符）。
- 标题覆盖格式：`{"pin:稳定ID": "简短标题"}`。此文件属于个人数据，被 Git 忽略。
- 网页显示北京时间的原始发布日期，按精确原始时间倒序排列；更新时间单独展示，
  完整时间戳保留于公开的 `/archive.json`。
- 导出只重写变化的 Markdown。R2 使用 `media/<SHA256>.<扩展名>`，重复媒体复用，
  远端分页列举后跳过已有且大小匹配的对象。上传前重新计算本地 SHA256。
- Pages 使用内容与 MIME 哈希检查已有资产，仅上传缺失资产；生产部署一次切换整站。
- 上传中断不会删除已上传媒体；重跑继续。每次发布前必须先重新导出和成功构建。
- 不自动删除旧文章或旧 R2 对象，避免源内容暂时不可见造成收藏丢失。

网页去除下载器添加的平台来源头和旧标题，保留原始正文。视频使用 HTML 播放器。
归档中已记录的失效图片显示“图片暂缺”。本批 109 条包含文章 24、回答 34、想法 51；
1273 次媒体引用去重为 1070 个文件，约 183.5 MiB。原始有 1 张无法取得的图片；
源列表声明 25 篇文章但实际只返回 24 篇，本站仅发布已取得内容。

## 图文阅读排版

正文使用桌面端 18px、手机端 17px 字号，配合主题的大号正文行距，方便阅读长文。
点击页面右上角的调色板图标（显示设置），可用“正文字号”滑块在 14–24px 间调节，
修改立即生效。选择保存在当前浏览器，刷新或切换文章后继续沿用；“恢复默认”会清除
手动设置，重新使用手机 17px、桌面 18px。浏览器之间、设备之间不自动同步此偏好。

导出时自动识别 `图1`、`图一`、`图（１）`、`图片一`、`第一张图`、`第1幅图`，以及
`图2-4`、`图一、三至四` 等连续或并列图号。不会将“图一样”“贴图一下”当成图号。
想法只有在全部图片集中于文末时才自动排版：图片移到首次引用的完整句子后，保留
原图号；重复引用只生成预览入口，未被提及的图片仍保留在末尾。文字顺序和图片内容不变。

点击图号可在当前位置打开图片预览，连续多图可以切换，关闭后回到阅读位置。
没有 JavaScript 时图号仍可跳转到对应图片。图片可点击放大，手机上限制预览高度。

文章和回答的图号可能指同一张图片中的子图，因此不按图片顺序自动猜测。
需人工核对的对应关系保存在本地 `results/<people>/site-figures.json`（不提交 Git）：

```json
{
  "answer:123": {
    "source_sha256": "原始 content.md 的正文分隔符之后全部 UTF-8 文本的 SHA256",
    "references": {"第一张图": [8], "图一": [3]}
  }
}
```

`references` 的键保留原文写法；值是排版前可用图片的序号，从 1 开始计数，已标为
“图片暂缺”的图片不计入。例如原文的“第一张图”因后来补写内容已变成第八张，显式映射
到 `[8]`。`图345` 这类连写不自动猜测，可以人工确认为 `[3, 4, 5]`。
长文仅增加图注和预览入口，图片保留原位置；想法仍执行就近排图。

每次增量导出都会重新执行排版；人工映射的正文摘要不匹配时会停止导出，要求重新
核对，避免作者编辑后图片错配。不要直接修改生成的 `site/src/content/posts/`。
2026-12-11 已整理 33 篇想法，另为 1 篇文章和 2 篇回答增加人工核对的图号入口。
本地原始正文、媒体和抓取记录均不受排版影响。

## 域名与首次配置

Pages 项目为 Direct Upload，生产分支 `main`，不连接存放个人正文的 Git 仓库。
在 Pages 项目添加 `note.sensor.dpdns.org` 自定义域名，将原先指向 mega 的 A 记录
替换为指向 `shouzhuo-archive.pages.dev` 的代理 CNAME。
R2 桶绑定自定义域名 `media.note.sensor.dpdns.org`，供浏览器直接加载媒体。
所有网页和媒体均公开，无需登录。Pages 和 R2 分别适用 Cloudflare 当前的免费额度，
超过额度按其价格计费；本流程不创建付费 Worker 或服务器。

## 验证和清理

```powershell
mamba run -n zhiarchive python -m pytest tests/test_site_export.py tests/test_site_figures.py tests/test_site_publish.py -q
pnpm --dir site check
pnpm --dir site build
mamba run -n zhiarchive python -m pytest tests/test_site_reading.py -q
```

字号交互测试使用 Firefox，自动启动并关闭本地构建预览，覆盖桌面、手机、刷新、
站内导航、恢复默认和无效本地设置；未构建站点时跳过。也可设置 `READING_SITE_URL`
检查指定的已部署站点，测试只修改临时浏览器上下文内的阅读偏好。

使用 Firefox 检查首页、三类归档、日期顺序、长文、搜索、图片及视频。
本地可用 `pnpm --dir site preview --host 127.0.0.1` 预览构建后的搜索；检查完按 Ctrl+C
关闭服务。不要把开发服务暴露到公网。主题保留了上游依赖，依赖审计仍有上游告警，
后续升级主题时需要继续处理；线上仅部署构建产物。

`site/dist/`、`site/.astro/` 为可重建产物，`site/node_modules/` 为可重装依赖，均不提交。
部署后可清理构建缓存和一次性上传脚本；保留原始归档、`manifest.json`、分页缓存、
`site-titles.json`、`site-figures.json`、`site-media.json` 以及 `states/`，供后续下载和同步使用。
主题来源和 MIT 许可见 `site/UPSTREAM.md` 和 `site/LICENSE`，该许可不覆盖收藏正文。
