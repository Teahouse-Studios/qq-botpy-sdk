import re
import struct
from dataclasses import dataclass
from typing import Optional

from .media_utils import parse_data_url

# 匹配带或不带替代文本的 QQ Markdown 图片尺寸标注（例如 ![#64px #32px] 或 ![图 #64px #32px]）。
_QQBOT_IMAGE_SIZE_RE = re.compile(r"!\[[^\]]*?#(\d+)px\s+#(\d+)px\]")


@dataclass(frozen=True)
class ImageSize:
    width: int
    height: int


DEFAULT_IMAGE_SIZE = ImageSize(512, 512)


def parse_image_size(data: bytes) -> Optional[ImageSize]:
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n":
        return ImageSize(*struct.unpack(">II", data[16:24]))
    if len(data) >= 10 and data[:6] in (b"GIF87a", b"GIF89a"):
        return ImageSize(*struct.unpack("<HH", data[6:10]))
    if len(data) >= 4 and data[:2] == b"\xff\xd8":
        offset = 2
        while offset + 9 <= len(data):
            if data[offset] != 0xFF:
                offset += 1
                continue
            marker = data[offset + 1]
            if marker in (0xC0, 0xC2):
                height, width = struct.unpack(">HH", data[offset + 5 : offset + 9])
                return ImageSize(width, height)
            if offset + 4 > len(data):
                break
            length = struct.unpack(">H", data[offset + 2 : offset + 4])[0]
            if length < 2:
                break
            offset += length + 2
    if len(data) >= 30 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        kind = data[12:16]
        if kind == b"VP8X":
            width = int.from_bytes(data[24:27], "little") + 1
            height = int.from_bytes(data[27:30], "little") + 1
            return ImageSize(width, height)
        if kind == b"VP8L" and data[20] == 0x2F:
            bits = int.from_bytes(data[21:25], "little")
            return ImageSize((bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1)
        if kind == b"VP8 " and data[23:26] == b"\x9d\x01\x2a":
            width, height = struct.unpack("<HH", data[26:30])
            return ImageSize(width & 0x3FFF, height & 0x3FFF)
    return None


def get_image_size_from_data_url(value: str) -> Optional[ImageSize]:
    parsed = parse_data_url(value)
    if parsed is None or not parsed.mime_type.startswith("image/"):
        return None
    return parse_image_size(parsed.data)


def format_qqbot_markdown_image(
    url: str,
    size: Optional[ImageSize] = None,
    *,
    alt: str = "",
    use_default_size: bool = True,
) -> str:
    """生成带可选替代文本与尺寸标注的 QQ Markdown 图片语法。

    :param url: 图片地址或 ``qqbot-media://`` 引用链接。
    :param size: 图片宽高，为 ``None`` 且启用默认尺寸时使用 ``DEFAULT_IMAGE_SIZE``。
    :param alt: 可选图片替代文本。
    :param use_default_size: 缺少 ``size`` 时是否附带默认尺寸标注。
    :return: 格式化后的 Markdown 图片字符串。
    :raises ValueError: 当 ``url`` 为空或不是字符串时抛出。
    """

    if not isinstance(url, str) or not url:
        raise ValueError("url 必须为非空字符串")
    dimensions = size if size is not None else (DEFAULT_IMAGE_SIZE if use_default_size else None)
    if dimensions is None:
        return f"![{alt}]({url})"
    size_tag = f"#{dimensions.width}px #{dimensions.height}px"
    label = f"{alt} {size_tag}" if alt else size_tag
    return f"![{label}]({url})"


def has_qqbot_image_size(markdown: str) -> bool:
    """判断 Markdown 文本中是否包含 QQ 图片尺寸标注。

    :param markdown: Markdown 文本。
    :return: 包含尺寸标注时返回 ``True``。
    """

    return _QQBOT_IMAGE_SIZE_RE.search(markdown) is not None


def extract_qqbot_image_size(markdown: str) -> Optional[ImageSize]:
    """从 Markdown 文本中提取首个 QQ 图片尺寸标注。

    :param markdown: Markdown 文本。
    :return: 提取所得的 :class:`ImageSize`，未匹配时返回 ``None``。
    """

    match = _QQBOT_IMAGE_SIZE_RE.search(markdown)
    return ImageSize(int(match.group(1)), int(match.group(2))) if match else None
