"""将文末编号图片放到引用附近，并为长文生成明确的看图入口。"""

import html
import re

IMAGE = re.compile(r"!\[([^\]]*)\]\((https://[^\s)]+)\)")
NUMBER = r"(?:[0-9０-９]+|[零〇一二两三四五六七八九十百]+(?![样下方]))"
NUMBERS = rf"{NUMBER}(?:\s*[-—–~～至到、，,及和与]\s*{NUMBER})*"
REFERENCE = re.compile(
    rf"(?<![上下])(?:图(?:片)?\s*(?:[（(]\s*{NUMBERS}\s*[）)]|{NUMBERS})"
    rf"|第\s*{NUMBER}\s*[张幅]图(?:片)?)"
)
PROTECTED = re.compile(r"!?\[[^\]]*\]\([^\n)]*\)|`+[^`]*`+|<[^>]*>")


def number_value(value: str) -> int:
    """读取阿拉伯数字、全角数字及一至九十九的中文图号。"""
    if value.isdecimal():
        return int(value)
    digits = {char: index for index, char in enumerate("零一二三四五六七八九")}
    digits.update({"〇": 0, "两": 2})
    if re.fullmatch(r"[一二两三四五六七八九]?十[一二三四五六七八九]?", value):
        left, right = value.split("十")
        return (digits.get(left, 1) if left else 1) * 10 + digits.get(right, 0)
    if value in digits:
        return digits[value]
    raise ValueError(f"需人工确认图号：{value}")


def reference_numbers(label: str) -> list[int]:
    """展开图一、三至四等列表和范围，保留引用顺序。"""
    value = re.sub(r"图|片|第|张|幅|[（）()]|\s", "", label)
    numbers = []
    for part in re.split(r"[、，,及和与]", value):
        bounds = re.split(r"[-—–~～至到]", part)
        start = number_value(bounds[0])
        if len(bounds) == 1:
            numbers.append(start)
        elif len(bounds) == 2 and start <= (end := number_value(bounds[1])) <= 99:
            numbers.extend(range(start, end + 1))
        else:
            raise ValueError(f"需人工确认图号：{label}")
    return list(dict.fromkeys(numbers))


def format_figures(
    body: str, kind: str, overrides: dict[str, list[int]] | None = None
) -> str:
    """自动整理想法的文末图库；文章和回答仅使用人工核对的对应关系。"""
    images = list(IMAGE.finditer(body))
    if not images or (kind != "pin" and not overrides):
        return body
    move = kind == "pin" and not IMAGE.sub("", body[images[0].start() :]).strip()
    if kind == "pin" and not move:
        return body
    overrides = overrides or {}
    protected = [(match.start(), match.end()) for match in PROTECTED.finditer(body)]
    references = []
    for match in REFERENCE.finditer(body):
        if any(start <= match.start() < end for start, end in protected):
            continue
        label = match.group()
        if kind != "pin" and label not in overrides:
            continue
        numbers = overrides.get(label)
        if numbers is None:
            numbers = reference_numbers(label)
        if not numbers or any(
            type(n) is not int or not 1 <= n <= len(images) for n in numbers
        ):
            raise ValueError(f"图号超出图片范围，需人工确认：{label}")
        references.append((match, numbers))
    if not references:
        return body

    def figure(index: int) -> str:
        """保留图片原始替代文字，使用稳定锚点和可见图注。"""
        image = images[index - 1]
        caption = (
            f"图{index}"
            if move
            else next(
                match.group() for match, numbers in references if index in numbers
            )
        )
        return (
            f'<figure id="figure-{index}" class="archive-figure">'
            f'<img src="{html.escape(image[2], quote=True)}" '
            f'alt="{html.escape(image[1] or caption, quote=True)}" loading="lazy">'
            f"<figcaption>{html.escape(caption)}</figcaption></figure>"
        )

    edits = []
    for match, numbers in references:
        ids = " ".join(f"figure-{n}" for n in numbers)
        link = (
            f'<a class="figure-ref" href="#figure-{numbers[0]}" '
            f'data-figure-ids="{ids}" title="查看对应图片">'
            f"{html.escape(match.group())}</a>"
        )
        edits.append((match.start(), match.end(), link))

    if move:
        prose_end = images[0].start()
        placed: set[int] = set()
        insertions: dict[int, list[int]] = {}
        for match, numbers in references:
            fresh = [n for n in numbers if n not in placed]
            if not fresh:
                continue
            # 在完整句子后插图，避免将“图一的例子”拆成两段。
            boundary = re.search(
                r"[。！？!?；;～]+[”’」』）)]*|\n\s*\n", body[match.end() : prose_end]
            )
            position = match.end() + boundary.end() if boundary else prose_end
            insertions.setdefault(position, []).extend(fresh)
            placed.update(fresh)
        for position, numbers in insertions.items():
            edits.append(
                (
                    position,
                    position,
                    "\n\n" + "\n\n".join(map(figure, numbers)) + "\n\n",
                )
            )
        remaining = [n for n in range(1, len(images) + 1) if n not in placed]
        edits.append(
            (prose_end, len(body), "\n\n" + "\n\n".join(map(figure, remaining)))
        )
    else:
        used = {n for _, numbers in references for n in numbers}
        edits.extend(
            (images[n - 1].start(), images[n - 1].end(), figure(n)) for n in used
        )
    for start, end, replacement in sorted(edits, reverse=True):
        body = body[:start] + replacement + body[end:]
    return body
