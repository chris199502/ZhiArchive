import json
from pathlib import Path

from archive.export_profile import (
    body_html,
    export_directory,
    fingerprint,
    needs_export,
    write_timeline,
)


def test_directory_uses_creation_time_in_shanghai_and_stable_id():
    """更新时间不能移动归档；文件名必须适用于 Windows。"""
    raw = {"id": "42", "created": 1609430400, "updated": 1800000000}
    assert export_directory(raw, "article") == Path("文章/2021/01/2021-01-01_000000_42")
    assert export_directory({"id": "43"}, "pin") == Path("想法/时间未知/43")


def test_incremental_retries_missing_or_failed_files_and_changed_content(tmp_path):
    """只有完整且正文未变化的条目可跳过，统计变化不触发下载。"""
    raw = {"id": "42", "content": "正文", "updated": 1}
    record = {
        "fingerprint": fingerprint(raw),
        "path": "item",
        "files": ["content.md"],
        "complete": True,
    }
    assert needs_export(record, raw, tmp_path)
    (tmp_path / "item").mkdir()
    (tmp_path / "item/content.md").write_text("正文", encoding="utf-8")
    assert not needs_export(record, raw | {"voteup_count": 123}, tmp_path)
    assert needs_export(record, raw | {"content": "修改正文"}, tmp_path)
    assert needs_export(record, raw | {"updated": 2}, tmp_path)
    assert needs_export(record | {"complete": False}, raw, tmp_path)
    assert needs_export(None, raw, tmp_path)


def test_pin_preserves_full_text_images_and_link():
    """想法分块必须保留全文、原图和链接。"""
    raw = {
        "content": [
            {"type": "text", "content": "<p>" + "长文" * 1000 + "</p>"},
            {
                "type": "image",
                "original_url": "https://pic1.zhimg.com/full.jpg",
                "url": "https://pic1.zhimg.com/thumb.jpg",
            },
            {
                "type": "link",
                "url": "https://zhuanlan.zhihu.com/p/1",
                "title": "关联文章",
            },
        ]
    }
    result = body_html(raw)
    assert "长文" * 1000 in result
    assert 'src="https://pic1.zhimg.com/full.jpg"' in result
    assert "关联文章" in result
    assert "https://zhuanlan.zhihu.com/p/1" in result


def test_timeline_sorts_creation_and_retains_missing_old_items(tmp_path):
    """跨类型时间线按发布时间排序，保留旧记录并显示下载状态。"""
    records = {
        "pin:2": {
            "title": "后发布",
            "type": "想法",
            "published_at": "2024-01-02T00:00:00+08:00",
            "updated_at": "",
            "url": "https://www.zhihu.com/pin/2",
            "path": "想法/2",
            "complete": True,
        },
        "answer:1": {
            "title": "先发布",
            "type": "回答",
            "published_at": "2023-01-02T00:00:00+08:00",
            "updated_at": "",
            "url": "https://www.zhihu.com/question/1/answer/1",
            "path": "回答/1",
            "complete": True,
        },
    }
    write_timeline(tmp_path, records)
    rows = json.loads((tmp_path / "timeline.json").read_text(encoding="utf-8"))
    assert [row["title"] for row in rows] == ["先发布", "后发布"]
    text = (tmp_path / "时间线.md").read_text(encoding="utf-8")
    assert text.index("先发布") < text.index("后发布")
    assert (tmp_path / "index.html").is_file()
