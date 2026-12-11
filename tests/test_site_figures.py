import re

import pytest

from archive import site_export


def gallery(count: int) -> str:
    """构造带独立地址的图片，便于验证顺序和数量。"""
    return "\n\n".join(
        f"![原图{i}](https://media.example/{i}.jpg)" for i in range(1, count + 1)
    )


@pytest.mark.parametrize(
    "label", ["图1", "图一", "图（１）", "第一张图", "第1幅图", "图片一"]
)
def test_reference_spellings(label: str) -> None:
    """不同写法均指向同一张图，且原有文字不改写。"""
    result = site_export.format_figures(
        f"看{label}的例子。后文。\n\n{gallery(1)}", "pin"
    )
    assert f">{label}</a>" in result
    assert result.index("<figure ") < result.index("后文")
    assert 'alt="原图1"' in result


def test_ranges_repeats_and_out_of_order_references() -> None:
    """乱序、连续图号及重复引用不丢图、不重复插图。"""
    body = f"先看图二。再看图一、三至四。再看图二。结束。\n\n{gallery(5)}"
    result = site_export.format_figures(body, "pin")
    assert re.findall(r'<figure id="figure-(\d+)"', result) == ["2", "1", "3", "4", "5"]
    assert 'data-figure-ids="figure-1 figure-3 figure-4"' in result
    assert result.count("<img ") == 5
    assert result.count('href="#figure-2"') == 2


@pytest.mark.parametrize(
    "text", ["像这张图一样。", "贴图一下。", "图表分析。", "图一方面有用。"]
)
def test_non_reference_words_are_unchanged(text: str) -> None:
    """不把普通中文词组误判成图一。"""
    body = text + "\n\n" + gallery(1)
    assert site_export.format_figures(body, "pin") == body


def test_links_and_code_are_not_rewritten() -> None:
    """链接地址、代码和链接文本不会生成嵌套链接或破坏地址。"""
    body = f"[图一](https://example.com/图二) `图三`。看图二。后文。\n\n{gallery(3)}"
    result = site_export.format_figures(body, "pin")
    assert "[图一](https://example.com/图二) `图三`" in result
    assert result.count('class="figure-ref"') == 1


def test_manual_mapping_keeps_long_article_images_in_place() -> None:
    """长文按人工核对的映射跳转，不按当前图片顺序猜第一张图。"""
    body = f"第一张图的例子。\n\n{gallery(3)}"
    result = site_export.format_figures(body, "answer", {"第一张图": [3]})
    assert 'href="#figure-3"' in result
    assert result.index("1.jpg") < result.index("2.jpg") < result.index("3.jpg")
    assert result.count("<figure ") == 1


def test_composite_figure_is_unchanged_without_mapping() -> None:
    """文章里的图号可能是子图，不能自动套用图片序号。"""
    body = gallery(1) + "\n\n图一和图二分别说明两个走势。"
    assert site_export.format_figures(body, "article") == body


def test_invalid_and_ambiguous_numbers_require_review() -> None:
    """越界和连写图号必须明确映射，不能静默连错图片。"""
    body = f"看看图345。\n\n{gallery(5)}"
    with pytest.raises(ValueError, match="图345"):
        site_export.format_figures(body, "pin")
    result = site_export.format_figures(body, "pin", {"图345": [3, 4, 5]})
    assert 'data-figure-ids="figure-3 figure-4 figure-5"' in result


def test_mixed_layout_is_not_reordered() -> None:
    """不自动移动已穿插正文的图片。"""
    body = "图一。\n\n" + gallery(1) + "\n\n继续解释。"
    assert site_export.format_figures(body, "pin") == body


@pytest.mark.parametrize("label", ["图十", "图十一", "图二十一", "图一至三"])
def test_chinese_tens_and_ranges(label: str) -> None:
    """十以上中文图号与中文范围仍使用图片序号。"""
    result = site_export.format_figures(f"看{label}。\n\n{gallery(21)}", "pin")
    assert f">{label}</a>" in result
    assert result.count("<figure ") == 21


def test_unsupported_chinese_number_is_not_silently_misread() -> None:
    """无法识别的中文图号不会被错误映射到另一张图。"""
    with pytest.raises(ValueError):
        site_export.format_figures(f"图百十。\n\n{gallery(10)}", "pin")
