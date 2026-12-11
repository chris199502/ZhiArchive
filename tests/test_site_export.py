import json
from pathlib import Path

import pytest

from archive.site_export import export_site


def source(root: Path) -> dict:
    """建立包含三类内容及重复媒体的归档。"""
    records = {}
    for kind, label, title in [
        ("article", "文章", "文章原来的名称"),
        ("answer", "回答", "问题原来的标题？"),
        ("pin", "想法", "这是一条很长很长的想法原文，不能直接拿整段话当标题"),
    ]:
        folder = root / kind
        (folder / "media").mkdir(parents=True)
        (folder / "media/a.jpg").write_bytes(b"same-image")
        (folder / "media/v.mp4").write_bytes(b"video")
        (folder / "content.md").write_text(
            f"# {title}\n\n- 来源：https://www.zhihu.com/test\n\n---\n\n正文内容\n\n![](media/a.jpg)\n\n[视频（MP4）](media/v.mp4)\n",
            encoding="utf-8",
        )
        records[f"{kind}:1"] = {
            "id": "1",
            "title": title,
            "type": label,
            "path": kind,
            "published_at": "2024-01-01T00:30:00+08:00",
            "updated_at": "2024-01-02T01:00:00+08:00",
            "files": ["content.md", "media/a.jpg", "media/v.mp4"],
            "failures": [],
        }
    manifest = {"people": "author", "items": records}
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (root / "site-titles.json").write_text(
        json.dumps({"pin:1": "提炼后的短标题"}), encoding="utf-8"
    )
    return manifest


def test_exports_original_titles_categories_dates_and_r2_media(tmp_path):
    """分类、北京时间、短标题、视频及内容寻址媒体都可发布。"""
    root, site = tmp_path / "source", tmp_path / "site"
    manifest = source(root)
    report = export_site(root, site, "https://media.example.com")
    assert report["posts"] == 3
    assert report["media"] == 2
    for key, record in manifest["items"].items():
        slug = key.replace(":", "-")
        text = (site / "src/content/posts" / f"{slug}.md").read_text(encoding="utf-8")
        expected = "提炼后的短标题" if key.startswith("pin:") else record["title"]
        assert f'title: "{expected}"' in text
        assert 'category: "' + record["type"] + '"' in text
        assert "published: 2024-01-01" in text
        assert "updated: 2024-01-02" in text
        assert "https://media.example.com/media/" in text
        assert "<video controls" in text
        assert "media/a.jpg" not in text
        assert "zhihu.com" not in text
    index = json.loads((site / "public/archive.json").read_text(encoding="utf-8"))
    assert index[0]["published_at"] == "2024-01-01T00:30:00+08:00"
    assert {row["category"] for row in index} == {"文章", "回答", "想法"}
    plan = json.loads((root / "site-media.json").read_text(encoding="utf-8"))
    assert len({item["key"] for item in plan}) == 2


def test_incremental_export_preserves_unchanged_files_and_marks_missing_image(tmp_path):
    """相同归档不重写文章，已知缺图不留下损坏外链。"""
    root, site = tmp_path / "source", tmp_path / "site"
    manifest = source(root)
    row = manifest["items"]["article:1"]
    row["failures"] = [{"url": "https://pic.example/deleted.jpg"}]
    with (root / row["path"] / "content.md").open("a", encoding="utf-8") as fp:
        fp.write("\n![](https://pic.example/deleted.jpg)\n")
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    export_site(root, site, "https://media.example.com")
    path = site / "src/content/posts/article-1.md"
    before = path.stat().st_mtime_ns
    report = export_site(root, site, "https://media.example.com")
    assert path.stat().st_mtime_ns == before
    assert report["written"] == 0
    assert "图片暂缺" in path.read_text(encoding="utf-8")
    assert "pic.example" not in path.read_text(encoding="utf-8")


def test_missing_media_or_unsafe_path_aborts_before_writing(tmp_path):
    """损坏的输入不能发布成缺图站点。"""
    root, site = tmp_path / "source", tmp_path / "site"
    source(root)
    (root / "article/media/a.jpg").unlink()
    with pytest.raises(FileNotFoundError):
        export_site(root, site, "https://media.example.com")
    assert not (site / "src/content/posts/article-1.md").exists()


def test_pin_figures_follow_chinese_references_without_changing_source(tmp_path):
    """中文图号就近排图，重复引用可预览，原始归档保持不变。"""
    root, site = tmp_path / "source", tmp_path / "site"
    source(root)
    path = root / "pin/content.md"
    original = "# 标题\n\n---\n\n先看图一的例子。随后讨论。再看第一张图。\n\n![](media/a.jpg)\n"
    path.write_text(original, encoding="utf-8")
    export_site(root, site, "https://media.example.com")
    result = (site / "src/content/posts/pin-1.md").read_text(encoding="utf-8").split("---", 2)[-1]
    assert 'class="figure-ref"' in result
    assert result.index('<figure ') < result.index("随后讨论")
    assert result.count('<figure ') == 1
    assert result.count('href="#figure-1"') == 2
    assert path.read_text(encoding="utf-8") == original
    assert export_site(root, site, "https://media.example.com")["written"] == 0


def test_changed_source_requires_review_of_manual_figure_mapping(tmp_path):
    """人工映射过期时停止导出，不覆盖已经生成的站点。"""
    root, site = tmp_path / "source", tmp_path / "site"
    source(root)
    export_site(root, site, "https://media.example.com")
    path = site / "src/content/posts/article-1.md"
    before = path.read_bytes()
    (root / "site-figures.json").write_text(json.dumps({
        "article:1": {"source_sha256": "old-body", "references": {"图一": [1]}}
    }), encoding="utf-8")
    with pytest.raises(ValueError, match="正文已变化"):
        export_site(root, site, "https://media.example.com")
    assert path.read_bytes() == before
