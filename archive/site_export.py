"""将个人归档转换为 Fuwari 文章及内容寻址的 R2 媒体清单。"""

import argparse
import hashlib
import html
import json
import mimetypes
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from archive.site_figures import format_figures


def source_file(root: Path, relative: str) -> Path:
    """读取归档内文件，拒绝越界路径与缺失文件。"""
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"归档路径越界：{relative}")
    if not path.is_file():
        raise FileNotFoundError(path)
    return path


def write_changed(path: Path, text: str) -> bool:
    """原子更新有变化的生成文件，保持未变化文件的时间戳。"""
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)
    return True


def local_date(value: str) -> str:
    """按北京时间生成展示日期，避免构建机时区改变时间线。"""
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("发布时间必须包含时区")
    return dt.astimezone(timezone(timedelta(hours=8))).date().isoformat()


def export_site(root: Path, site: Path, media_base: str) -> dict:
    """生成 Fuwari 内容和可增量上传的 R2 媒体清单。"""
    root = root.resolve()
    url = urlsplit(media_base)
    if url.scheme != "https" or not url.hostname or url.query or url.fragment:
        raise ValueError("媒体地址必须是 HTTPS 地址")
    media_base = media_base.rstrip("/")
    manifest = json.loads(
        source_file(root, "manifest.json").read_text(encoding="utf-8")
    )
    title_path = root / "site-titles.json"
    titles = (
        json.loads(title_path.read_text(encoding="utf-8"))
        if title_path.exists()
        else {}
    )
    figure_path = root / "site-figures.json"
    figure_layouts = (
        json.loads(figure_path.read_text(encoding="utf-8"))
        if figure_path.exists()
        else {}
    )
    media, posts, index = {}, {}, []
    for key, row in sorted(
        manifest["items"].items(), key=lambda pair: (pair[1]["published_at"], pair[0])
    ):
        kind, item_id = key.split(":", 1)
        if (
            kind not in {"article", "answer", "pin"}
            or not item_id.isascii()
            or not item_id.isdecimal()
        ):
            raise ValueError(f"不支持的条目：{key}")
        slug = f"{kind}-{item_id}"
        text = source_file(root, row["path"] + "/content.md").read_text(
            encoding="utf-8"
        )
        _, separator, body = text.partition("\n---\n")
        if not separator:
            raise ValueError(f"缺少正文分隔符：{key}")
        layout = figure_layouts.get(key, {})
        if layout and layout.get("source_sha256") != hashlib.sha256(body.encode()).hexdigest():
            raise ValueError(f"正文已变化，请重新核对 site-figures.json：{key}")
        title = row["title"].strip()
        if kind == "pin":
            fallback = re.split(r"[。！？!?\n]", title)[0].strip()
            title = titles.get(key) or fallback[:24].rstrip("，、： ")
            if not title or len(title) > 32:
                raise ValueError(f"想法标题应为 1 至 32 个字符：{key}")
        for name in dict.fromkeys(row["files"]):
            if not name.startswith("media/"):
                continue
            path = source_file(root, row["path"] + "/" + name)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            object_key = f"media/{digest}{path.suffix.lower()}"
            mime = mimetypes.guess_type(path.name)[0]
            if not mime or not mime.startswith(("image/", "video/")):
                raise ValueError(f"不支持的媒体类型：{name}")
            media.setdefault(
                object_key,
                {
                    "key": object_key,
                    "source": path.relative_to(root).as_posix(),
                    "sha256": digest,
                    "size": path.stat().st_size,
                    "content_type": mime,
                },
            )
            destination = f"{media_base}/{object_key}"
            if mime.startswith("video/"):
                body = re.sub(
                    r"\[视频（MP4）\]\(" + re.escape(name) + r"\)",
                    f'<video controls preload="metadata" src="{destination}"></video>',
                    body,
                )
            body = body.replace(name, destination)
        for failure in row.get("failures", []):
            body = re.sub(
                r"!\[[^\]]*\]\(" + re.escape(failure["url"]) + r"\)",
                "_（图片暂缺）_",
                body,
            )
        if re.search(r"(?:\(|src=[\"'])media/", body):
            raise ValueError(f"存在未转换的本地媒体引用：{key}")
        snippet = re.sub(r"!\[[^\]]*\]\([^)]*\)|<[^>]+>", " ", body)
        snippet = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", snippet)
        snippet = re.sub(r"\s+", " ", html.unescape(snippet)).strip(" #*_\n")[:140]
        body = format_figures(body, kind, layout.get("references"))
        metadata = {
            "title": title.replace("\n", " "),
            "description": snippet,
            "category": row["type"],
            "publishedTimestamp": row["published_at"],
        }
        frontmatter = [
            f"{name}: {json.dumps(value, ensure_ascii=False)}"
            for name, value in metadata.items()
        ]
        frontmatter += [
            f"published: {local_date(row['published_at'])}",
            "tags: []",
            "draft: false",
        ]
        if row.get("updated_at"):
            frontmatter.append(f"updated: {local_date(row['updated_at'])}")
        posts[slug] = (
            "---\n" + "\n".join(frontmatter) + "\n---\n\n" + body.strip() + "\n"
        )
        index.append(
            {
                "key": key,
                "slug": slug,
                "title": title,
                "category": row["type"],
                "published_at": row["published_at"],
                "updated_at": row.get("updated_at", ""),
                "url": f"/posts/{slug}/",
            }
        )
    written = sum(
        write_changed(site / "src/content/posts" / f"{slug}.md", text)
        for slug, text in posts.items()
    )
    write_changed(
        site / "public/archive.json",
        json.dumps(index, ensure_ascii=False, indent=2) + "\n",
    )
    write_changed(
        root / "site-media.json",
        json.dumps(list(media.values()), ensure_ascii=False, indent=2) + "\n",
    )
    return {"posts": len(posts), "media": len(media), "written": written}


def main() -> None:
    """从命令行生成内容；不联网、不修改原始归档。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--site", type=Path, default=Path("site"))
    parser.add_argument("--media-base", required=True)
    args = parser.parse_args()
    print(
        json.dumps(
            export_site(args.root, args.site, args.media_base), ensure_ascii=False
        )
    )


if __name__ == "__main__":
    main()
