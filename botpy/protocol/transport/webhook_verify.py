from functools import lru_cache
from typing import Dict, Optional, Tuple

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey


def derive_ed25519_seed(bot_secret: str) -> bytes:
    """按照 QQ Webhook 规范从 AppSecret 生成 32 字节 Ed25519 种子。

    :param bot_secret: 机器人 AppSecret 字符串。
    :return: 32 字节密钥种子。
    :raises ValueError: 当 ``bot_secret`` 为空字符串时抛出。
    """

    secret = bot_secret.encode("utf-8")
    if not secret:
        raise ValueError("bot_secret 不能为空")
    repeat_count = (32 + len(secret) - 1) // len(secret)
    return (secret * repeat_count)[:32]


@lru_cache(maxsize=64)
def derive_ed25519_keypair(bot_secret: str) -> Tuple[Ed25519PrivateKey, Ed25519PublicKey]:
    """根据 ``bot_secret`` 生成并缓存对应的 Ed25519 私钥与公钥。

    :param bot_secret: 机器人 AppSecret 字符串。
    :return: 由私钥与公钥组成的二元组。
    """

    private_key = Ed25519PrivateKey.from_private_bytes(derive_ed25519_seed(bot_secret))
    return private_key, private_key.public_key()


def ed25519_sign(
    bot_secret: str,
    message: bytes,
    *,
    private_key: Optional[Ed25519PrivateKey] = None,
) -> str:
    """使用指定密钥或由 ``bot_secret`` 生成的私钥计算十六进制 Ed25519 签名。

    :param bot_secret: 机器人 AppSecret 字符串。
    :param message: 待签名的原始字节数据。
    :param private_key: 可选的预生成 Ed25519 私钥。
    :return: 十六进制编码的签名字符串。
    """

    key = private_key if private_key is not None else derive_ed25519_keypair(bot_secret)[0]
    return key.sign(message).hex()


def verify_webhook_signature(
    *,
    body: bytes,
    timestamp: str,
    signature: str,
    bot_secret: str,
    public_key: Optional[Ed25519PublicKey] = None,
) -> bool:
    """校验 QQ Webhook 请求的 Ed25519 签名是否有效。

    :param body: 原始请求体字节数据。
    :param timestamp: ``X-Signature-Timestamp`` 请求标头值。
    :param signature: ``X-Signature-Ed25519`` 十六进制签名字符串。
    :param bot_secret: 机器人 AppSecret 字符串。
    :param public_key: 可选的预生成 Ed25519 公钥。
    :return: 签名校验通过时返回 ``True``。
    """

    try:
        signature_bytes = bytes.fromhex(signature)
        key = public_key if public_key is not None else derive_ed25519_keypair(bot_secret)[1]
        key.verify(signature_bytes, timestamp.encode("utf-8") + body)
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False


def sign_validation_response(
    *,
    plain_token: str,
    event_ts: str,
    bot_secret: str,
    private_key: Optional[Ed25519PrivateKey] = None,
) -> Dict[str, str]:
    """为 Webhook 回调地址验证请求生成签名响应。

    :param plain_token: 平台下发的验证令牌。
    :param event_ts: 平台下发的验证时间戳。
    :param bot_secret: 机器人 AppSecret 字符串。
    :param private_key: 可选的预生成 Ed25519 私钥。
    :return: 包含 ``plain_token`` 与 ``signature`` 的响应字典。
    """

    message = (event_ts + plain_token).encode("utf-8")
    return {
        "plain_token": plain_token,
        "signature": ed25519_sign(bot_secret, message, private_key=private_key),
    }
