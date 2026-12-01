import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from archive.memos_bundle import write_bundle


def make_source(root: Path) -> dict:
    """创建包含正文、图片和视频的最小归档。"""
    folder = root / "回答/2024/01/item"
    (folder / "media").mkdir(parents=True)
    (folder / "media/a.jpg").write_bytes(b"image")
    (folder / "media/b.mp4").write_bytes(b"video")
    (folder / "content.md").write_text(
        "# 原标题\n\n- 作者：作者\n- 来源：https://www.zhihu.com/answer/1\n\n---\n\n"
        "完整正文\n\n![](media/a.jpg)\n\n[视频（MP4）](media/b.mp4)\n",
        encoding="utf-8",
    )
    item = {
        "id": "1",
        "type": "回答",
        "title": "原标题",
        "path": "回答/2024/01/item",
        "published_at": "2024-01-02T00:30:00+08:00",
        "updated_at": "2024-01-03T00:30:00+08:00",
        "files": ["content.md", "media/a.jpg", "media/b.mp4"],
        "failures": [],
    }
    manifest = {"people": "author", "items": {"answer:1": item}}
    (root / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
    )
    return manifest


def test_native_bundle_preserves_time_and_private_category_without_platform_header(
    tmp_path,
):
    """原生导入包包含私有权限、分类、原始时间和附件摘要。"""
    root = tmp_path / "source"
    make_source(root)
    output = tmp_path / "import.zip"
    write_bundle(root, output, "藏巧守拙")
    with zipfile.ZipFile(output) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["format"] == "memos-export"
        assert manifest["counts"] == {"memos": 1, "attachments": 2}
        record = json.loads(
            archive.read(
                next(
                    n
                    for n in archive.namelist()
                    if n.startswith("memos/") and n.endswith(".json")
                )
            )
        )
        assert record["visibility"] == "PRIVATE"
        assert record["createTime"] == "2024-01-01T16:30:00Z"
        assert record["updateTime"] == "2024-01-02T16:30:00Z"
        content = archive.read(record["contentPath"]).decode()
        assert content.startswith("# 原标题\n")
        assert "#藏巧守拙/回答" in content
        assert "完整正文" in content
        assert "zhihu" not in content
        assert "来源：" not in content
        assert "media/" not in content
        assert "![](/file/attachments/" in content
        assert "[视频（MP4）]" not in content
        for attachment in record["attachments"]:
            assert (
                hashlib.sha256(archive.read(attachment["path"])).hexdigest()
                == attachment["sha256"]
            )
            assert len(attachment["uid"]) <= 36


def test_rerun_keeps_ids_and_marks_known_missing_image(tmp_path):
    """固定笔记与附件 ID 支持去重，缺图不保留失效外链。"""
    root = tmp_path / "source"
    manifest = make_source(root)
    row = manifest["items"]["answer:1"]
    folder = root / row["path"]
    url = "https://picx.zhimg.com/deleted.jpg"
    with (folder / "content.md").open("a", encoding="utf-8") as fp:
        fp.write(f"\n![]({url})\n")
    row["failures"] = [{"url": url, "error": "404"}]
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    for name in ("one", "two"):
        write_bundle(root, tmp_path / f"{name}.zip", "藏巧守拙")
    with (
        zipfile.ZipFile(tmp_path / "one.zip") as a,
        zipfile.ZipFile(tmp_path / "two.zip") as b,
    ):
        assert a.namelist() == b.namelist()
        record = next(
            n for n in a.namelist() if n.startswith("memos/") and n.endswith(".json")
        )
        assert a.read(record) == b.read(record)
        content = a.read(record.replace(".json", ".md")).decode()
        assert url not in content
        assert "图片暂缺" in content


@pytest.mark.parametrize("problem", ["missing", "escape"])
def test_bad_attachment_aborts_without_leaving_partial_bundle(tmp_path, problem):
    """缺文件或越界路径不能生成一个貌似完整的导入包。"""
    root = tmp_path / "source"
    manifest = make_source(root)
    row = manifest["items"]["answer:1"]
    if problem == "missing":
        (root / row["path"] / "media/a.jpg").unlink()
    else:
        row["path"] = "../outside"
        (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises((ValueError, FileNotFoundError)):
        write_bundle(root, tmp_path / "bad.zip", "藏巧守拙")
    assert not (tmp_path / "bad.zip").exists()
