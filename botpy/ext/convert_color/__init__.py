# -*- coding: utf-8 -*-
from typing import Union


def start(color: Union[tuple, str]) -> int:
    """将 RGB 三元组或十六进制颜色字符串转换为单个整数值。

    :param color: RGB 三元组（例如 ``(255, 255, 255)``）或十六进制颜色字符串（例如 ``"#ffffff"``）
    :return: 转换后的整数颜色值
    :raises TypeError: 颜色格式或取值无效时抛出
    """
    colors = []
    if isinstance(color, tuple):
        if len(color) == 3:
            for items in color:
                if not isinstance(items, int) or items not in range(256):
                    raise TypeError(
                        "RGB 颜色必须为包含 3 个整数的元组，且每个数值的取值范围为 0 到 255，例如 (255, 255, 255)"
                    )
                colors.append(items)
        else:
            raise TypeError(
                "RGB 颜色必须为包含 3 个整数的元组，且每个数值的取值范围为 0 到 255，例如 (255, 255, 255)"
            )
    elif isinstance(color, str):
        colour = color.replace("#", "")
        if len(colour) == 6:
            for items in (colour[:2], colour[2:4], colour[4:]):
                try:
                    items = int(items, 16)
                except ValueError:
                    raise TypeError(f"十六进制颜色值“{color}”无效")
                if items not in range(256):
                    raise TypeError(f"十六进制颜色值“{color}”无效")
                colors.append(items)
        else:
            raise TypeError('十六进制颜色字符串必须包含 6 位十六进制字符，例如 "#ffffff"')
    else:
        raise TypeError('颜色值必须为 RGB 三元组（例如 (255, 255, 255)）或十六进制颜色字符串（例如 "#ffffff"）')
    return colors[0] + 256 * colors[1] + (256**2) * colors[2]
