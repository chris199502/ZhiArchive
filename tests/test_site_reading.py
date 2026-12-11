"""对构建后的阅读站点验证字号控件、记忆和默认值。"""

import functools
import http.server
import os
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from playwright.sync_api import Page, sync_playwright


@pytest.fixture(scope="module")
def site_url() -> Iterator[str]:
    """使用指定站点或本地构建，并在测试后关闭预览服务。"""
    if url := os.environ.get("READING_SITE_URL"):
        yield url.rstrip("/")
        return
    dist = Path(__file__).resolve().parents[1] / "site/dist"
    if not (dist / "index.html").is_file():
        pytest.skip("先执行 pnpm --dir site build")
    server = http.server.ThreadingHTTPServer(
        ("127.0.0.1", 0),
        functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(dist)),
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def assert_font(page: Page, size: int) -> None:
    """检查实际正文大小，避免主题规则覆盖字号设置。"""
    page.wait_for_function(
        "size => getComputedStyle(document.querySelector('.custom-md p')).fontSize === `${size}px`",
        arg=size,
    )


@pytest.mark.parametrize("width,default", [(1280, 18), (390, 17)])
def test_reading_size_controls_persist_and_reset(
    site_url: str, width: int, default: int
) -> None:
    """桌面和手机均可调字号，刷新、切换文章后保持，重置恢复响应式默认值。"""
    with sync_playwright() as p:
        browser = p.firefox.launch()
        try:
            page = browser.new_page(viewport={"width": width, "height": 900})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(
                site_url + "/posts/pin-2030209857454880530/", wait_until="networkidle"
            )
            assert_font(page, default)
            page.locator("#display-settings-switch").click()
            slider = page.get_by_role("slider", name="正文字号")
            assert slider.count() == 1, "显示设置应提供正文字号滑块"
            slider.focus()
            slider.press("End")
            assert_font(page, 24)
            assert page.evaluate("localStorage.getItem('reading-font-size')") == "24"
            assert not page.evaluate(
                "document.documentElement.scrollWidth > innerWidth"
            )
            page.reload(wait_until="networkidle")
            assert_font(page, 24)
            # 通过站点导航触发 Swup，再打开另一篇正文。
            page.locator('#navbar a[href="/"]').first.click()
            page.wait_for_url(site_url + "/")
            page.locator('a[href*="/posts/"]').first.click()
            page.wait_for_function("!!document.querySelector('.custom-md p')")
            assert_font(page, 24)
            page.locator("#display-settings-switch").click()
            page.get_by_role("button", name="恢复默认字号").click()
            assert_font(page, default)
            assert page.evaluate("localStorage.getItem('reading-font-size')") is None
            assert not errors, errors
        finally:
            browser.close()


def test_invalid_stored_reading_size_uses_default(site_url: str) -> None:
    """损坏或越界的本地设置不会让正文变成异常字号。"""
    with sync_playwright() as p:
        browser = p.firefox.launch()
        try:
            page = browser.new_page(viewport={"width": 1280, "height": 900})
            page.add_init_script("localStorage.setItem('reading-font-size', '999')")
            page.goto(
                site_url + "/posts/pin-2030209857454880530/", wait_until="networkidle"
            )
            assert_font(page, 18)
        finally:
            browser.close()
