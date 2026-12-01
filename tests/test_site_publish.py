import hashlib
import json
from pathlib import Path

import pytest

from archive.site_publish import media_pending, pages_plan, upload_media


def test_pages_plan_deduplicates_content_and_changes_with_mime(tmp_path: Path) -> None:
    """同内容同类型复用资产，类型或内容变化必须产生新键。"""
    (tmp_path / "index.html").write_text("hello")
    (tmp_path / "copy.html").write_text("hello")
    (tmp_path / "same.txt").write_text("hello")
    plan = pages_plan(tmp_path)
    assert len(plan["assets"]) == 2
    assert plan["manifest"]["/index.html"] == plan["manifest"]["/copy.html"]
    assert plan["manifest"]["/index.html"] != plan["manifest"]["/same.txt"]
    before = plan["manifest"]["/index.html"]
    (tmp_path / "index.html").write_text("changed")
    assert pages_plan(tmp_path)["manifest"]["/index.html"] != before


def test_media_pagination_skips_existing_same_size() -> None:
    """分页检查远端，跳过已存在的文件并修复大小异常的文件。"""
    calls = []

    def api(method: str, path: str, **kwargs: dict) -> dict:
        """模拟两页对象列表。"""
        calls.append(path)
        if len(calls) == 1:
            return {
                "result": [{"key": "a", "size": 1}],
                "result_info": {"is_truncated": True, "cursor": "next"},
            }
        return {"result": [{"key": "b", "size": 9}]}

    rows = [{"key": "a", "size": 1}, {"key": "b", "size": 2}, {"key": "c", "size": 3}]
    assert [r["key"] for r in media_pending(api, "/bucket", rows)] == ["b", "c"]
    assert "cursor=next" in calls[1]
    assert "cursor=" not in calls[0]


def test_changed_source_aborts_media_upload(tmp_path: Path) -> None:
    """上传前校验归档哈希，不能将变化的字节放到旧的内容键下。"""
    (tmp_path / "a.jpg").write_bytes(b"changed")
    rows = [
        {
            "source": "a.jpg",
            "sha256": hashlib.sha256(b"old").hexdigest(),
            "key": "media/key.jpg",
            "size": 3,
            "content_type": "image/jpeg",
        }
    ]
    (tmp_path / "site-media.json").write_text(json.dumps(rows))
    calls = []

    def api(method: str, path: str, **kwargs: dict) -> dict:
        """记录上传请求。"""
        calls.append(method)
        return {"result": []}

    with pytest.raises(ValueError, match="SHA256"):
        upload_media(api, "/bucket", tmp_path)
    assert calls == ["GET"]
