"""使用 Firefox 登录态增量导出个人发表内容，保留原始数据与时间线。"""

import argparse
import asyncio
import hashlib
import html
import json
import re
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, quote, urlencode, urlsplit

from playwright.async_api import APIRequestContext, Page, async_playwright
from playwright.async_api import Error as PlaywrightError

from archive.config import settings
from archive.core.archiver import (
    ZhihuContentWorker,
    format_text_archive_html,
    format_text_archive_markdown,
)
from archive.core.base import TargetType
from archive.core.profile import (
    ProfileContentType,
    build_profile_api_url,
    build_profile_referer,
    clean_profile_text,
    normalize_people,
    parse_profile_item,
)

LABELS = {"answer": "回答", "article": "文章", "pin": "想法"}
SHANGHAI = timezone(timedelta(hours=8))


async def fetch_items(
    request: APIRequestContext, root: Path, people: str, kind: str
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """按服务端游标读取完整列表，每页落盘，访问受限时立即停止。"""
    offset = 0
    items = {}
    content_type = ProfileContentType(kind)
    while True:
        await asyncio.sleep(settings.profile_request_min_interval_seconds + 1)
        url = build_profile_api_url(content_type, people, offset, 20)
        parts = urlsplit(url)
        params = parse_qs(parts.query)
        if kind != "pin":
            params["include"] = [
                "data[*].content,created,updated,created_time,updated_time"
            ]
        url = parts._replace(query=urlencode(params, doseq=True)).geturl()
        response = await request.get(
            url,
            headers={"Referer": build_profile_referer(content_type, people=people)},
            timeout=60000,
        )
        if response.status != 200:
            raise RuntimeError(
                f"{kind} offset={offset}: HTTP {response.status}，停止请求"
            )
        payload = await response.json()
        if not isinstance(payload.get("data"), list) or not isinstance(
            payload.get("paging"), dict
        ):
            raise TypeError("列表结构异常，不能判定完成")
        save_json(root / "raw" / f"{kind}-{offset}.json", payload)
        for item in payload["data"]:
            items[str(item["id"])] = item
        paging = payload["paging"]
        print(
            f"{kind}: {len(items)}/{paging.get('totals', '?')} end={paging.get('is_end')}",
            flush=True,
        )
        if paging.get("is_end") is True:
            return list(items.values()), {
                "expected": paging.get("totals"),
                "fetched": len(items),
                "is_end": True,
            }
        next_query = parse_qs(urlsplit(paging.get("next", "")).query)
        next_offset = int(next_query.get("offset", [offset + 20])[0])
        if not payload["data"] or not offset < next_offset <= 10_000_000:
            raise RuntimeError("分页未结束但游标没有推进，保留断点并停止")
        offset = next_offset


async def export_item(
    page: Page,
    request: APIRequestContext | None,
    root: Path,
    raw: dict[str, Any],
    kind: str,
) -> dict[str, Any]:
    """复用项目正文转换器，以 Firefox 生成可离线阅读的分类归档。"""
    directory = export_directory(raw, kind)
    destination = root / directory
    save_json(destination / "raw.json", raw)
    item = parse_profile_item(raw, ProfileContentType(kind))
    content = body_html(raw)
    if not content.strip():
        raise ValueError("正文为空，原始数据已保留，不能标记成功")
    title = (
        item.title or clean_profile_text(content, 100) or f"{LABELS[kind]} {item.id}"
    )
    # 原始正文只在禁止脚本和联网的本地页面中转换，不执行其中的代码。
    await page.set_content(
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'">'
        + '<article class="Post-Main"><div class="RichText ztext">'
        + content
        + "</div></article>"
    )
    await page.evaluate(r"""() => {
        document.querySelectorAll('script,style,iframe,object,embed,form,link,base').forEach(e=>e.remove());
        document.querySelectorAll('[href],[src]').forEach(e=>{
            for (const name of ['href','src']) {
                const value=e.getAttribute(name);
                if (value && !/^(https?:|\/\/|data:image\/)/i.test(value)) e.removeAttribute(name);
            }
        });
    }""")
    previews = await page.locator(
        "img[data-original]"
    ).evaluate_all("""els => Object.fromEntries(els.map(e => [
        e.getAttribute('data-original'), e.getAttribute('data-actualsrc') || e.getAttribute('src')
    ]).filter(([original, preview]) => preview && preview !== original && preview.startsWith('https://')))""")
    worker = ZhihuContentWorker()
    target = {
        "title": title,
        "author": item.author,
        "link": item.url,
        "fetched_at": datetime.now().isoformat(),
    }
    archive = await worker.extract_text_archive(
        page, target, TargetType.ARTICLE, item.url
    )
    archive.update(
        title=title,
        target_type=LABELS[kind],
        author=item.author,
        author_url=item.author_url,
        published_at=local_time(raw.get("created_time") or raw.get("created")),
        updated_at=local_time(raw.get("updated_time") or raw.get("updated")),
    )
    await page.set_content(
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'">'
        + archive["html"]
    )
    urls = await page.locator("img, video, source").evaluate_all(
        "els => [...new Set(els.map(e=>e.getAttribute('src')).filter(Boolean))]"
    )
    files = ["raw.json", "info.json", "content.html", "content.md"]
    failures = []
    info_path = destination / "info.json"
    media_fallbacks = (
        json.loads(info_path.read_text(encoding="utf-8")).get("media_fallbacks", [])
        if info_path.exists()
        else []
    )
    for url in urls:
        parsed = urlsplit(url)
        if parsed.scheme == "data":
            continue
        if parsed.scheme != "https" or not (parsed.hostname or "").endswith(
            (".zhimg.com", ".vzuu.com")
        ):
            failures.append({"url": url, "error": "非知乎媒体地址，保留原链接"})
            continue
        suffix = Path(parsed.path).suffix.lower()
        suffix = (
            suffix
            if suffix in {".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".mp4"}
            else ".img"
        )
        identity = parsed._replace(query="").geturl() if suffix == ".mp4" else url
        relative = (
            "media/" + hashlib.sha256(identity.encode()).hexdigest()[:24] + suffix
        )
        path = destination / relative
        try:
            if not path.is_file():
                if request is None:
                    raise RuntimeError("离线模式，待联网补抓媒体")
                await asyncio.sleep(0.2)
                response = await request.get(
                    url, headers={"Referer": item.url}, timeout=60000, max_redirects=0
                )
                preview = previews.get(url)
                if (
                    response.status == 404
                    and preview
                    and (urlsplit(preview).hostname or "").endswith(".zhimg.com")
                ):
                    response = await request.get(
                        preview,
                        headers={"Referer": item.url},
                        timeout=60000,
                        max_redirects=0,
                    )
                    if response.status == 200:
                        media_fallbacks.append(
                            {
                                "original": url,
                                "used": preview,
                                "reason": "原图 404，保存正文提供的预览图",
                            }
                        )
                if response.status != 200:
                    raise RuntimeError(f"媒体 HTTP {response.status}")
                expected = (
                    ("video/", "application/octet-stream")
                    if suffix == ".mp4"
                    else ("image/",)
                )
                if not response.headers.get("content-type", "").startswith(expected):
                    raise RuntimeError("媒体响应类型不正确")
                data = await response.body()
                if not data:
                    raise RuntimeError("媒体文件为空")
                path.parent.mkdir(parents=True, exist_ok=True)
                temporary = path.with_suffix(path.suffix + ".tmp")
                temporary.write_bytes(data)
                temporary.replace(path)
            archive["html"] = archive["html"].replace(
                html.escape(url, quote=True), relative
            )
            archive["markdown"] = archive["markdown"].replace(url, relative)
            files.append(relative)
        except (OSError, ValueError, RuntimeError, PlaywrightError) as error:
            failures.append({"url": url, "error": str(error)})
    record = {
        "id": item.id,
        "type": LABELS[kind],
        "title": title,
        "url": item.url,
        "published_at": archive["published_at"],
        "updated_at": archive["updated_at"],
        "downloaded_at": datetime.now(SHANGHAI).isoformat(),
        "path": directory.as_posix(),
        "fingerprint": fingerprint(raw),
        "files": files,
        "complete": not failures,
        "failures": failures,
        "media_fallbacks": media_fallbacks,
    }
    atomic_write(destination / "content.html", format_text_archive_html(archive))
    atomic_write(destination / "content.md", format_text_archive_markdown(archive))
    save_json(destination / "info.json", record)
    return record


async def run_export(people: str, offline: bool = False) -> dict[str, Any]:
    """逐条增量保存并刷新清单，中断后重跑即可继续。"""
    people = normalize_people(people)
    root = settings.results_dir / people
    manifest_path = root / "manifest.json"
    manifest = (
        json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest_path.exists()
        else {"people": people, "items": {}}
    )
    records = manifest["items"]
    report = {
        "started_at": datetime.now(SHANGHAI).isoformat(),
        "offline": offline,
        "lists": {},
        "written": 0,
        "skipped": 0,
        "failed": [],
    }
    state = settings.states_dir / "zhihu.state.json"
    async with async_playwright() as playwright:
        browser = await playwright.firefox.launch(headless=offline)
        context = await browser.new_context(
            storage_state=str(state) if state.exists() and not offline else None,
            locale="zh-CN",
            timezone_id="Asia/Shanghai",
        )
        page = await context.new_page()
        try:
            if not offline and not any(
                cookie["name"] == "z_c0" for cookie in await context.cookies()
            ):
                await page.goto("https://www.zhihu.com/signin")
                print("请在 Firefox 中登录；登录后自动继续。", flush=True)
                for _ in range(300):
                    await asyncio.sleep(2)
                    if any(
                        cookie["name"] == "z_c0" for cookie in await context.cookies()
                    ):
                        break
                else:
                    raise RuntimeError("尚未登录，停止下载")
            if not offline:
                await context.storage_state(path=str(state))
            for kind in LABELS:
                if offline:
                    cached = {}
                    totals = None
                    is_end = False
                    for path in sorted((root / "raw").glob(f"{kind}-*.json")):
                        payload = json.loads(path.read_text(encoding="utf-8"))
                        cached.update(
                            (str(item["id"]), item) for item in payload["data"]
                        )
                        totals = payload["paging"].get("totals")
                        is_end |= payload["paging"].get("is_end") is True
                    items = list(cached.values())
                    stats = {
                        "expected": totals,
                        "fetched": len(items),
                        "is_end": is_end,
                    }
                else:
                    items, stats = await fetch_items(
                        context.request, root, people, kind
                    )
                report["lists"][kind] = stats
                for raw in items:
                    key = f"{kind}:{raw['id']}"
                    if needs_export(records.get(key), raw, root):
                        try:
                            record = await export_item(
                                page,
                                None if offline else context.request,
                                root,
                                raw,
                                kind,
                            )
                            records[key] = record
                            report["written"] += 1
                            if not record["complete"]:
                                report["failed"].append(
                                    {"key": key, "errors": record["failures"]}
                                )
                            save_json(manifest_path, manifest)
                            print(
                                f"{key}: saved, media={len(record['files']) - 4}, complete={record['complete']}",
                                flush=True,
                            )
                        except (
                            OSError,
                            ValueError,
                            RuntimeError,
                            PlaywrightError,
                        ) as error:
                            report["failed"].append({"key": key, "error": str(error)})
                            print(f"{key}: FAILED {error}", flush=True)
                    else:
                        report["skipped"] += 1
                write_timeline(root, records)
        except (OSError, ValueError, TypeError, RuntimeError, PlaywrightError) as error:
            report["failed"].append({"error": str(error)})
            print(f"STOP: {error}", flush=True)
        finally:
            save_json(manifest_path, manifest)
            write_timeline(root, records)
            report["finished_at"] = datetime.now(SHANGHAI).isoformat()
            save_json(root / "last-run.json", report)
            save_json(
                root
                / "runs"
                / (datetime.now(SHANGHAI).strftime("%Y%m%d-%H%M%S") + ".json"),
                report,
            )
            await browser.close()
    return report


def main() -> None:
    """提供可重复运行的增量命令以及不联网的缓存恢复模式。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("people")
    parser.add_argument(
        "--offline", action="store_true", help="仅整理已缓存内容，不联网"
    )
    args = parser.parse_args()
    report = asyncio.run(run_export(args.people, args.offline))
    summary = report | {"failed": len(report["failed"])}
    print(json.dumps(summary, ensure_ascii=False, indent=2), flush=True)
    incomplete = len(report["lists"]) != len(LABELS) or any(
        not stats["is_end"] or stats["expected"] not in (None, stats["fetched"])
        for stats in report["lists"].values()
    )
    if report["failed"] or incomplete:
        raise SystemExit(1)


def local_time(value: int | None) -> str:
    """把原始秒时间戳转换为北京时间，缺失时留空。"""
    return datetime.fromtimestamp(value, SHANGHAI).isoformat() if value else ""


def export_directory(raw: dict[str, Any], kind: str) -> Path:
    """使用发布时间和 ID 生成稳定的分类路径。"""
    item_id = str(raw["id"])
    if not item_id.isascii() or not item_id.isdecimal():
        raise ValueError("内容 ID 必须是数字")
    created = raw.get("created_time") or raw.get("created")
    if not created:
        return Path(LABELS[kind], "时间未知", item_id)
    dt = datetime.fromtimestamp(created, SHANGHAI)
    return Path(LABELS[kind], dt.strftime("%Y/%m/%Y-%m-%d_%H%M%S_") + item_id)


def canonical_html(value: str) -> list[tuple]:
    """按 HTML 语义记录内容，避免属性排列顺序导致虚假更新。"""
    tokens: list[tuple] = []
    parser = HTMLParser()
    parser.handle_starttag = lambda tag, attrs: tokens.append(
        ("start", tag, sorted(attrs, key=lambda attr: attr[0]))
    )
    parser.handle_endtag = lambda tag: tokens.append(("end", tag))
    parser.handle_data = lambda text: tokens.append(("text", text))
    parser.feed(value)
    parser.close()
    return tokens


def fingerprint(raw: dict[str, Any]) -> str:
    """只对正文与编辑元数据取摘要，点赞数量变化不触发重抓。"""
    values = {
        key: raw.get(key)
        for key in (
            "content",
            "content_html",
            "title",
            "question",
            "created",
            "created_time",
            "updated",
            "updated_time",
            "repin",
        )
    }
    question = values.get("question")
    if isinstance(values["content"], list):
        values["content"] = [
            {
                key: block.get(key)
                for key in ("type", "video_id", "duration", "width", "height")
            }
            if block.get("type") == "video"
            else {
                key: canonical_html(value)
                if key in {"content", "own_text"} and isinstance(value, str)
                else value
                for key, value in block.items()
            }
            for block in values["content"]
        ]
    for key in ("content", "content_html"):
        if isinstance(values[key], str):
            values[key] = canonical_html(values[key])
    if isinstance(question, dict):
        values["question"] = {key: question.get(key) for key in ("id", "title")}
    serialized = json.dumps(values, sort_keys=True, ensure_ascii=False)
    # 知乎轮换图片 CDN 主机；路径中的内容 ID 不变，不代表作者编辑。
    serialized = re.sub(
        r"https://pic[0-9ax]*\.zhimg\.com/", "https://pic.zhimg.com/", serialized
    )
    return hashlib.sha256(serialized.encode()).hexdigest()


def needs_export(
    record: dict[str, Any] | None, raw: dict[str, Any], root: Path
) -> bool:
    """跳过完整且未变化的条目，损坏或失败的归档自动补抓。"""
    if not record or not record.get("complete"):
        return True
    current = fingerprint(raw)
    if record.get("fingerprint") != current:
        previous = root / record["path"] / "raw.json"
        if (
            not previous.is_file()
            or fingerprint(json.loads(previous.read_text(encoding="utf-8"))) != current
        ):
            return True
    files = record.get("files", [])
    return not files or any(
        not (root / record["path"] / name).is_file() for name in files
    )


def body_html(raw: dict[str, Any]) -> str:
    """保留回答文章全文，并合并想法的文字、原图和链接分块。"""
    content = raw.get("content") or raw.get("content_html") or ""
    if isinstance(content, str):
        return content
    blocks = []
    for block in content:
        kind = block.get("type")
        if kind == "text":
            blocks.append(block.get("content") or block.get("own_text") or "")
        elif kind == "image":
            url = block.get("original_url") or block.get("url") or ""
            preview = html.escape(block.get("url") or url, quote=True)
            escaped = html.escape(url, quote=True)
            blocks.append(
                f'<p><img src="{escaped}" data-original="{escaped}" data-actualsrc="{preview}" alt=""></p>'
            )
        elif kind == "video":
            playlist = (
                block.get("video_info", {}).get("playlist")
                or block.get("playlist")
                or []
            )
            variants = (
                list(playlist.values()) if isinstance(playlist, dict) else playlist
            )
            if not variants:
                raise ValueError("视频没有可用播放地址，原始数据已保留")
            best = max(
                variants,
                key=lambda variant: (
                    variant.get("height", 0),
                    variant.get("bitrate", 0),
                ),
            )
            url = html.escape(best.get("url") or best.get("play_url") or "", quote=True)
            blocks.append(
                f'<p><video controls width="640" src="{url}"></video></p><p><a href="{url}">视频（MP4）</a></p>'
            )
        elif kind == "link":
            url = block.get("url") or block.get("link_url") or ""
            title = block.get("title") or url
            blocks.append(
                f'<p><a href="{html.escape(url, quote=True)}">{html.escape(title)}</a></p>'
            )
        else:
            raise ValueError(f"尚未处理的想法分块：{kind}；原始数据已保留")
    return "\n".join(blocks)


def atomic_write(path: Path, text: str) -> None:
    """先写临时文件，完成后替换，防止中断写坏索引。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def save_json(path: Path, payload: Any) -> None:
    """以 UTF-8 原子保存可读 JSON。"""
    atomic_write(path, json.dumps(payload, ensure_ascii=False, indent=2))


def write_timeline(root: Path, records: dict[str, dict[str, Any]]) -> None:
    """写入跨类型时间线及分类索引，发布时间升序，未知时间放末尾。"""
    rows = sorted(
        records.values(),
        key=lambda row: (row.get("published_at") or "9999", row["path"]),
    )
    save_json(root / "timeline.json", rows)
    for label in ("", *LABELS.values()):
        selected = [row for row in rows if not label or row["type"] == label]
        lines = [
            "# 发布时间线",
            "",
            "按北京时间发布时间从早到晚排列；更新时间单独保留。",
            "",
        ]
        links = []
        for row in selected:
            relative = Path(row["path"])
            if label:
                relative = relative.relative_to(label)
            href = quote((relative / "content.html").as_posix())
            title = row["title"].replace("\n", " ")
            date = row.get("published_at") or "时间未知"
            status = "" if row.get("complete") else " [待补抓]"
            lines.append(
                f"- {date} · {row['type']} · [{title.replace('[', '(').replace(']', ')')}]({href}){status}"
            )
            links.append(
                f'<li>{html.escape(date)} · {row["type"]} · <a href="{href}">{html.escape(title)}</a>{status}</li>'
            )
        directory = root / label if label else root
        atomic_write(directory / "时间线.md", "\n".join(lines) + "\n")
        atomic_write(
            directory / "index.html",
            '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>发布时间线</title><style>body{max-width:1100px;margin:40px auto;font:16px/1.8 sans-serif}li{margin:12px 0}</style><h1>发布时间线</h1><p>北京时间 · 发布时间从早到晚</p><ol>'
            + "".join(links)
            + "</ol></html>",
        )


if __name__ == "__main__":
    main()
