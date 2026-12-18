# -*- coding: utf-8 -*-
from typing import Any, Dict


def read(yaml_path) -> Dict[str, Any]:
    """读取指定路径的 YAML 文件。

    :param yaml_path: YAML 文件路径。
    :return: 解析所得的配置内容。
    :raises ImportError: 当运行环境未安装 ``PyYAML`` 可选依赖时抛出。
    """

    try:
        import yaml
    except ImportError as exc:
        raise ImportError(
            "读取 YAML 配置需要安装 PyYAML，请执行 `pip install 'qq-botpy-sdk[yaml]'`。"
        ) from exc

    # 指定 UTF-8 编码，避免配置文件包含中文时出现乱码。
    with open(yaml_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)
