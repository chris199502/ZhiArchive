"""使用 Firefox 登录态增量导出个人发表内容，保留原始数据与时间线。"""

import hashlib
import html
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

LABELS = {"answer": "回答", "article": "文章", "pin": "想法"}
SHANGHAI = timezone(timedelta(hours=8))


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
    if isinstance(question, dict):
        values["question"] = {key: question.get(key) for key in ("id", "title")}
    return hashlib.sha256(
        json.dumps(values, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def needs_export(
    record: dict[str, Any] | None, raw: dict[str, Any], root: Path
) -> bool:
    """跳过完整且未变化的条目，损坏或失败的归档自动补抓。"""
    if (
        not record
        or not record.get("complete")
        or record.get("fingerprint") != fingerprint(raw)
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
            blocks.append(f'<p><img src="{html.escape(url, quote=True)}" alt=""></p>')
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
