"""将个人归档转换为 Memos 原生导入包，固定 ID 支持重复导入去重。"""

import argparse
import hashlib
import json
import mimetypes
import re
import zipfile
from datetime import datetime, timezone
from pathlib import Path


def archive_time(value: str) -> str:
    """将带时区的源时间转换为原生格式要求的 UTC 秒时间。"""
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("源时间必须包含时区")
    return (
        dt.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    )


def source_file(root: Path, relative: str) -> Path:
    """拒绝超出归档根目录的路径以及缺失文件。"""
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"归档路径越界：{relative}")
    if not path.is_file():
        raise FileNotFoundError(path)
    return path


def write_bundle(root: Path, output: Path, author: str) -> dict:
    """生成保留原始时间和分类的 Memos 原生导入包。"""
    if not author or any(c.isspace() or c in "/#" for c in author):
        raise ValueError("作者名称必须可用作一个分类标签")
    root = root.resolve()
    manifest = json.loads(
        source_file(root, "manifest.json").read_text(encoding="utf-8")
    )
    records = []
    for key, row in sorted(
        manifest["items"].items(), key=lambda pair: pair[1]["published_at"]
    ):
        if row["type"] not in {"文章", "回答", "想法"}:
            raise ValueError(f"不支持的分类：{row['type']}")
        uid = (
            "m"
            + hashlib.sha256(f"{manifest['people']}:{key}".encode()).hexdigest()[:31]
        )
        text = source_file(root, row["path"] + "/content.md").read_text(
            encoding="utf-8"
        )
        header, separator, body = text.partition("\n---\n")
        if not separator:
            raise ValueError(f"缺少正文分隔符：{key}")
        del header
        attachments = []
        for name in dict.fromkeys(row["files"]):
            if not name.startswith("media/"):
                continue
            path = source_file(root, row["path"] + "/" + name)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            attachment_uid = (
                "a" + hashlib.sha256(f"{uid}:{name}:{digest}".encode()).hexdigest()[:31]
            )
            mime = mimetypes.guess_type(path.name)[0]
            if not mime or not mime.startswith(("image/", "video/")):
                raise ValueError(f"不支持的媒体：{name}")
            attachments.append(
                {
                    "uid": attachment_uid,
                    "filename": path.name,
                    "type": mime,
                    "size": path.stat().st_size,
                    "sha256": digest,
                    "path": f"attachments/{attachment_uid}/{path.name}",
                    "createTime": archive_time(row["published_at"]),
                    "source": path,
                }
            )
            if mime.startswith("video/"):
                body = re.sub(r"\[视频（MP4）\]\(" + re.escape(name) + r"\)", "", body)
            body = body.replace(name, f"/file/attachments/{attachment_uid}")
        for failure in row.get("failures", []):
            body = re.sub(
                r"!\[[^\]]*\]\(" + re.escape(failure["url"]) + r"\)",
                "_（图片暂缺）_",
                body,
            )
        if re.search(r"(?:\(|src=[\"'])media/", body):
            raise ValueError(f"仍有未转换的本地媒体引用：{key}")
        title = row["title"].replace("\n", " ")
        content = f"# {title}\n\n#{author}/{row['type']}\n\n{body.strip()}\n"
        if len(content.encode()) > 131072:
            raise ValueError(f"正文超过 128 KiB：{key}")
        record = {
            "uid": uid,
            "creator": "archive",
            "createTime": archive_time(row["published_at"]),
            "updateTime": archive_time(row.get("updated_at") or row["published_at"]),
            "state": "NORMAL",
            "visibility": "PRIVATE",
            "pinned": False,
            "contentPath": f"memos/{uid}.md",
            "attachments": attachments,
        }
        records.append((record, content))
    counts = {
        "memos": len(records),
        "attachments": sum(len(record["attachments"]) for record, _ in records),
    }
    bundle_manifest = {
        "format": "memos-export",
        "formatVersion": "1.0",
        "generator": {"name": "archive-import", "version": "1"},
        "exportTime": archive_time(datetime.now(timezone.utc).isoformat()),
        "scope": {
            "kind": "USER",
            "user": {"username": "archive", "displayName": author},
        },
        "counts": counts,
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(output.suffix + ".tmp")
    try:
        with zipfile.ZipFile(
            temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1
        ) as archive:
            archive.writestr(
                "manifest.json", json.dumps(bundle_manifest, ensure_ascii=False)
            )
            for record, content in records:
                for attachment in record["attachments"]:
                    path = attachment.pop("source")
                    archive.write(path, attachment["path"])
                archive.writestr(
                    f"memos/{record['uid']}.json",
                    json.dumps(record, ensure_ascii=False),
                )
                archive.writestr(record["contentPath"], content)
        temporary.replace(output)
    finally:
        temporary.unlink(missing_ok=True)
    return counts


def main() -> None:
    """提供只生成导入包的命令；认证和实际导入由 Memos 完成。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("author")
    args = parser.parse_args()
    print(
        json.dumps(
            write_bundle(args.root, args.output, args.author), ensure_ascii=False
        )
    )


if __name__ == "__main__":
    main()
