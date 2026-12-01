"""增量上传 R2 媒体并通过 Cloudflare Pages Direct Upload 发布静态站点。"""

import argparse
import base64
import hashlib
import json
import mimetypes
import os
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from archive.site_export import source_file


def pages_plan(dist: Path) -> dict:
    """按内容与 MIME 生成可去重的 Pages 资产及完整路径清单。"""
    manifest, assets = {}, {}
    for path in sorted(dist.rglob("*")):
        if not path.is_file():
            continue
        if path.is_symlink() or not path.resolve().is_relative_to(dist.resolve()):
            raise ValueError(f"构建文件越界：{path}")
        if path.stat().st_size > 25 * 1024 * 1024:
            raise ValueError(f"Pages 资产超过 25 MiB：{path}")
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        data = path.read_bytes()
        key = hashlib.sha256(mime.encode() + b"\0" + data).hexdigest()[:32]
        manifest["/" + path.relative_to(dist).as_posix()] = key
        assets.setdefault(
            key,
            {
                "key": key,
                "value": base64.b64encode(data).decode(),
                "metadata": {"contentType": mime},
                "base64": True,
            },
        )
    if not manifest or len(manifest) > 20000 or "/index.html" not in manifest:
        raise ValueError("Pages 构建必须包含 index.html，且最多 20000 个文件")
    return {"manifest": manifest, "assets": list(assets.values())}


def media_pending(api: Callable, prefix: str, rows: list[dict]) -> list[dict]:
    """分页列举远端对象，仅返回缺失或大小不匹配的媒体。"""
    existing, cursor = {}, ""
    while True:
        query = urlencode(
            {
                "per_page": 1000,
                "prefix": "media/",
                **({"cursor": cursor} if cursor else {}),
            }
        )
        response = api("GET", prefix + "/objects?" + query)
        existing.update({row["key"]: row["size"] for row in response["result"]})
        info = response.get("result_info", {})
        if not info.get("is_truncated"):
            break
        next_cursor = info.get("cursor")
        if not next_cursor or next_cursor == cursor:
            raise ValueError("R2 返回无效分页游标")
        cursor = next_cursor
    return [row for row in rows if existing.get(row["key"]) != row["size"]]


def upload_media(api: Callable, prefix: str, root: Path) -> dict:
    """校验并发上传缺失媒体；失败则中断，后续重跑自动续传。"""
    root = root.resolve()
    rows = json.loads(source_file(root, "site-media.json").read_text(encoding="utf-8"))
    pending = media_pending(api, prefix, rows)

    def upload(row: dict) -> None:
        """上传一个经 SHA256 验证的媒体文件。"""
        data = source_file(root, row["source"]).read_bytes()
        if hashlib.sha256(data).hexdigest() != row["sha256"]:
            raise ValueError(f"SHA256 校验失败，请重新导出：{row['source']}")
        expected = "media/" + row["sha256"]
        if not row["key"].startswith(expected + "."):
            raise ValueError("媒体键与 SHA256 不匹配")
        api(
            "PUT",
            prefix + "/objects/" + quote(row["key"], safe="/"),
            body=data,
            headers={
                "Content-Type": row["content_type"],
                "Cache-Control": "public, max-age=31536000, immutable",
            },
        )

    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(upload, pending))
    return {"uploaded": len(pending), "skipped": len(rows) - len(pending)}


def publish_pages(api: Callable, prefix: str, dist: Path) -> dict:
    """上传缺失的静态资产，然后原子发布完整的生产环境部署。"""
    plan = pages_plan(dist)
    token = api("GET", prefix + "/upload-token")["result"]["jwt"]
    headers = {"Authorization": "Bearer " + token}
    hashes = [asset["key"] for asset in plan["assets"]]
    missing = set(
        api(
            "POST",
            "/pages/assets/check-missing",
            payload={"hashes": hashes},
            headers=headers,
        )["result"]
    )
    batch, size = [], 0
    for asset in plan["assets"]:
        if asset["key"] not in missing:
            continue
        if batch and size + len(asset["value"]) > 8 * 1024 * 1024:
            api("POST", "/pages/assets/upload", payload=batch, headers=headers)
            batch, size = [], 0
        batch.append(asset)
        size += len(asset["value"])
    if batch:
        api("POST", "/pages/assets/upload", payload=batch, headers=headers)
    api(
        "POST",
        "/pages/assets/upsert-hashes",
        payload={"hashes": hashes},
        headers=headers,
    )
    boundary = "archive-" + uuid.uuid4().hex
    fields = {"manifest": json.dumps(plan["manifest"]), "branch": "main"}
    body = (
        "".join(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'
            for name, value in fields.items()
        )
        + f"--{boundary}--\r\n"
    )
    deployment = api(
        "POST",
        prefix + "/deployments",
        body=body.encode(),
        headers={"Content-Type": "multipart/form-data; boundary=" + boundary},
    )["result"]
    return {
        "id": deployment["id"],
        "url": deployment["url"],
        "uploaded": len(missing),
        "skipped": len(hashes) - len(missing),
    }


def main() -> None:
    """使用环境变量凭据发布，禁止将密钥写入项目或日志。"""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--site", type=Path, default=Path("site"))
    args = parser.parse_args()
    config = json.loads((args.site / "cloudflare.json").read_text(encoding="utf-8"))
    token = os.environ["CLOUDFLARE_API_TOKEN"]

    def api(
        method: str,
        path: str,
        *,
        payload: object = None,
        body: bytes | None = None,
        headers: dict | None = None,
    ) -> dict:
        """调用官方 REST API，错误中不输出认证信息。"""
        request_headers = {"Authorization": "Bearer " + token, **(headers or {})}
        if payload is not None:
            body = json.dumps(payload).encode()
            request_headers["Content-Type"] = "application/json"
        request = Request(
            "https://api.cloudflare.com/client/v4" + path,
            data=body,
            headers=request_headers,
            method=method,
        )
        try:
            with urlopen(request, timeout=180) as response:
                result = json.load(response)
        except HTTPError as exc:
            raise RuntimeError(
                f"Cloudflare {method} {path}: HTTP {exc.code}；修复后可重新运行续传"
            ) from None
        if not result.get("success"):
            raise RuntimeError(f"Cloudflare {method} {path}: {result.get('errors')}")
        return result

    account = "/accounts/" + config["account_id"]
    print(
        json.dumps(
            upload_media(api, account + "/r2/buckets/" + config["bucket"], args.root)
        )
    )
    print(
        json.dumps(
            publish_pages(
                api,
                account + "/pages/projects/" + config["project"],
                args.site / "dist",
            )
        )
    )


if __name__ == "__main__":
    main()
