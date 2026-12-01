import json
from pathlib import Path
from typing import ClassVar

import pytest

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


@pytest.mark.asyncio
async def test_fetch_follows_server_cursor_and_saves_each_page(tmp_path, monkeypatch):
    """分页按照服务端游标推进，不把少于 limit 的页当成结束。"""
    from archive import export_profile as exporter

    calls = []
    pages = [
        {
            "data": [{"id": "1"}],
            "paging": {
                "totals": 2,
                "is_end": False,
                "next": "https://www.zhihu.com/api/v4/members/test/answers?offset=20&limit=20",
            },
        },
        {"data": [{"id": "2"}], "paging": {"totals": 2, "is_end": True}},
    ]

    class Request:
        async def get(self, url, **kwargs):
            calls.append(url)
            payload = pages[len(calls) - 1]

            class Response:
                status = 200

                async def json(self):
                    return payload

            return Response()

    async def no_sleep(_):
        pass

    monkeypatch.setattr(exporter.asyncio, "sleep", no_sleep)
    items, report = await exporter.fetch_items(Request(), tmp_path, "test", "answer")
    assert [item["id"] for item in items] == ["1", "2"]
    assert "offset=20" in calls[1]
    assert report == {"expected": 2, "fetched": 2, "is_end": True}
    assert (tmp_path / "raw/answer-20.json").is_file()


@pytest.mark.asyncio
async def test_fetch_stops_on_access_restriction(tmp_path):
    """遇到知乎拒绝访问时立即停下，不重试和伪造成功。"""
    from archive.export_profile import fetch_items

    class Request:
        async def get(self, url, **kwargs):
            class Response:
                status = 403

            return Response()

    with pytest.raises(RuntimeError, match="403"):
        await fetch_items(Request(), tmp_path, "test", "answer")


@pytest.mark.asyncio
@pytest.mark.parametrize("missing_original", [False, True])
async def test_firefox_exports_full_pin_and_local_image(tmp_path, missing_original):
    """使用真实 Firefox 离线验证正文转换、图片本地化及增量跳过。"""
    from playwright.async_api import async_playwright

    from archive.export_profile import export_item

    raw = {
        "id": "42",
        "type": "pin",
        "created": 1609430400,
        "author": {"name": "作者", "url_token": "test"},
        "content": [
            {"type": "text", "content": "<p>完整正文<strong>加粗</strong></p>"},
            {
                "type": "image",
                "original_url": "https://pic1.zhimg.com/full.png",
                "url": "https://pic1.zhimg.com/preview.png",
            },
            {
                "type": "video",
                "video_id": "7",
                "playlist": [{"height": 720, "url": "https://vdn3.vzuu.com/movie.mp4"}],
            },
        ],
    }

    class Request:
        async def get(self, url, **kwargs):
            assert url in {
                "https://pic1.zhimg.com/full.png",
                "https://pic1.zhimg.com/preview.png",
                "https://vdn3.vzuu.com/movie.mp4",
            }

            class Response:
                status = 404 if missing_original and url.endswith("full.png") else 200
                headers: ClassVar = {
                    "content-type": "video/mp4" if url.endswith(".mp4") else "image/png"
                }

                async def body(self):
                    return b"test-image"

            return Response()

    async with async_playwright() as playwright:
        browser = await playwright.firefox.launch()
        page = await browser.new_page()
        await page.route("**/*", lambda route: route.abort())
        try:
            record = await export_item(page, Request(), tmp_path, raw, "pin")
        finally:
            await browser.close()
    assert record["complete"]
    assert not needs_export(record, raw, tmp_path)
    text = (tmp_path / record["path"] / "content.md").read_text(encoding="utf-8")
    assert "完整正文**加粗**" in text
    assert "media/" in text
    assert "https://pic1.zhimg.com/full.png" not in text
    assert record["published_at"] == "2021-01-01T00:00:00+08:00"
    assert len(record.get("media_fallbacks", [])) == int(missing_original)
    assert any(name.endswith(".mp4") for name in record["files"])
    assert "https://vdn3.vzuu.com/movie.mp4" not in text


def test_pin_video_uses_best_supplied_quality_and_ignores_expiring_signature():
    """只用列表已提供的播放地址，签名更新不改变正文的增量摘要。"""
    video = {
        "type": "video",
        "video_id": "123",
        "video_info": {
            "playlist": {
                "sd": {
                    "height": 480,
                    "url": "https://vdn3.vzuu.com/SD/movie.mp4?auth_key=one",
                },
                "hd": {
                    "height": 1080,
                    "url": "https://vdn3.vzuu.com/HD/movie.mp4?auth_key=one",
                },
            }
        },
    }
    raw = {"content": [video]}
    rendered = body_html(raw)
    assert "<video" in rendered
    assert "/HD/movie.mp4" in rendered
    assert "/SD/movie.mp4" not in rendered
    updated = json.loads(json.dumps(raw).replace("auth_key=one", "auth_key=two"))
    assert fingerprint(raw) == fingerprint(updated)


def test_cdn_rotation_does_not_redownload_or_require_rebuilding_old_archives(tmp_path):
    """轮换的 CDN 主机不是编辑，旧版清单可依据原始数据继续增量。"""
    old = {
        "id": "1",
        "content": '<p>正文</p><img src="https://picx.zhimg.com/v2-abc.jpg">',
    }
    new = {"id": "1", "content": old["content"].replace("picx", "pica")}
    assert fingerprint(old) == fingerprint(new)
    assert fingerprint(new) != fingerprint(
        {"id": "1", "content": new["content"].replace("v2-abc", "v2-def")}
    )
    (tmp_path / "item").mkdir()
    (tmp_path / "item/raw.json").write_text(json.dumps(old), encoding="utf-8")
    (tmp_path / "item/content.md").write_text("正文", encoding="utf-8")
    record = {
        "fingerprint": "legacy-hash",
        "path": "item",
        "files": ["raw.json", "content.md"],
        "complete": True,
    }
    assert not needs_export(record, new, tmp_path)
    assert needs_export(record, new | {"updated": 2}, tmp_path)


def test_html_attribute_order_does_not_change_incremental_fingerprint():
    """服务端重排 HTML 属性不触发更新，文字和链接变化仍能检测。"""
    a = '<a class="hash_tag" href="https://www.zhihu.com/topic/1" data-pin-topic="topic:1">正文</a>'
    b = '<a data-pin-topic="topic:1" class="hash_tag" href="https://www.zhihu.com/topic/1">正文</a>'
    for old, new in (
        ({"content": a}, {"content": b}),
        (
            {"content": [{"type": "text", "content": a}]},
            {"content": [{"type": "text", "content": b}]},
        ),
    ):
        assert fingerprint(old) == fingerprint(new)
    assert fingerprint({"content": a}) != fingerprint(
        {"content": a.replace("topic/1", "topic/2")}
    )
    assert fingerprint({"content": a}) != fingerprint(
        {"content": a.replace("正文", "修改")}
    )
