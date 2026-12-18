"""HTTP 代理配置的解析、校验与安全描述。

框架的 REST API、访问令牌请求和 Gateway WebSocket 均基于 httpx，因此统一将代理配置
规范化为 :class:`httpx.Proxy`。代理地址支持携带用户名和密码，日志中仅保留用户名。
"""

import importlib.util
from typing import Optional, Union

import httpx

# 框架支持的代理协议，使用 `socks5` 或 `socks5h` 需要额外安装 `socksio`。
PROXY_SCHEMES = ("http", "https", "socks5", "socks5h")
SOCKS_PROXY_SCHEMES = ("socks5", "socks5h")

# `proxy` 参数接受的配置类型。
ProxyConfig = Union[str, httpx.Proxy, httpx.URL]


def normalize_proxy(value: Optional[ProxyConfig]) -> Optional[httpx.Proxy]:
    """将 ``proxy`` 配置规范化为 :class:`httpx.Proxy`。

    ``None`` 和空白字符串表示不使用代理。字符串必须为带主机名的
    ``http``、``https``、``socks5`` 或 ``socks5h`` URL，也可以直接传入已构造的
    ``httpx.Proxy`` 或 ``httpx.URL``。校验失败时抛出 :class:`ValueError`，
    类型不支持时抛出 :class:`TypeError`。
    """

    if value is None:
        return None
    if isinstance(value, str):
        candidate = value.strip()
        if not candidate:
            return None
        if _has_invalid_characters(candidate):
            raise ValueError("代理 URL 不得包含控制字符或空白字符")
        try:
            proxy = httpx.Proxy(candidate)
        except (ValueError, httpx.InvalidURL) as exc:
            raise ValueError(f"代理 URL 无效：{value!r}（{exc}）") from exc
    elif isinstance(value, httpx.Proxy):
        # 已是 `httpx.Proxy` 时保留原有的 auth、headers 与 ssl_context 配置。
        proxy = value
    elif isinstance(value, httpx.URL):
        try:
            proxy = httpx.Proxy(value)
        except (ValueError, httpx.InvalidURL) as exc:
            raise ValueError(f"代理 URL 无效：{value!r}（{exc}）") from exc
    else:
        raise TypeError("proxy 必须为 str、httpx.Proxy、httpx.URL 或 None")

    _validate_proxy(proxy)
    return proxy


def describe_proxy(proxy: Optional[ProxyConfig]) -> str:
    """返回可安全写入日志的代理描述，隐藏密码和查询参数。"""

    if proxy is None:
        return "<none>"
    if not isinstance(proxy, httpx.Proxy):
        try:
            proxy = normalize_proxy(proxy)
        except (TypeError, ValueError):
            return "<invalid proxy>"
        if proxy is None:
            return "<none>"
    url = proxy.url
    host = url.host or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    try:
        port = url.port
    except (ValueError, httpx.InvalidURL):
        port = None
    netloc = f"{host}:{port}" if port is not None else host
    credentials = f"{proxy.auth[0]}:***@" if proxy.auth else ""
    return f"{url.scheme}://{credentials}{netloc}"


def _validate_proxy(proxy: httpx.Proxy) -> None:
    url = proxy.url
    if url.scheme not in PROXY_SCHEMES:
        raise ValueError(f"不支持的代理协议 {url.scheme!r}，可选协议为 {', '.join(PROXY_SCHEMES)}")
    if not url.host:
        raise ValueError("代理 URL 必须包含主机名")
    try:
        port = url.port
    except (ValueError, httpx.InvalidURL) as exc:
        raise ValueError(f"代理端口无效：{describe_proxy(proxy)!r}") from exc
    if port is not None and not 0 < port < 65536:
        raise ValueError(f"代理端口 {port} 超出有效范围")
    if url.scheme in SOCKS_PROXY_SCHEMES and importlib.util.find_spec("socksio") is None:
        raise ValueError("使用 socks5 代理需要先安装 socksio，可执行 pip install 'httpx[socks]'")


def _has_invalid_characters(value: str) -> bool:
    return any(ord(character) < 32 or ord(character) == 127 or character.isspace() for character in value)


__all__ = (
    "PROXY_SCHEMES",
    "ProxyConfig",
    "describe_proxy",
    "normalize_proxy",
)
