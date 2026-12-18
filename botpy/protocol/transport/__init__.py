import importlib
from typing import Any, Dict, List, Tuple

from .base import EventHandler, EventTransport

_LAZY_EXPORTS: Dict[str, Tuple[str, str]] = {
    "GatewayShardPool": (".gateway", "GatewayShardPool"),
    "GatewayTransport": (".gateway", "GatewayTransport"),
    "GatewayWebSocket": (".gateway", "GatewayWebSocket"),
    "build_gateway_session": (".gateway", "build_gateway_session"),
    "AiohttpWebhookServer": (".webhook", "AiohttpWebhookServer"),
    "AsyncioWebhookServer": (".webhook", "AsyncioWebhookServer"),
    "WebhookRequest": (".webhook", "WebhookRequest"),
    "WebhookRequestHandler": (".webhook", "WebhookRequestHandler"),
    "WebhookResponse": (".webhook", "WebhookResponse"),
    "WebhookServerAdapter": (".webhook", "WebhookServerAdapter"),
    "WebhookTransport": (".webhook", "WebhookTransport"),
    "ed25519_sign": (".webhook_verify", "ed25519_sign"),
    "sign_validation_response": (".webhook_verify", "sign_validation_response"),
    "verify_webhook_signature": (".webhook_verify", "verify_webhook_signature"),
}

__all__ = (
    "AiohttpWebhookServer",
    "AsyncioWebhookServer",
    "EventHandler",
    "EventTransport",
    "GatewayShardPool",
    "GatewayTransport",
    "GatewayWebSocket",
    "WebhookRequest",
    "WebhookRequestHandler",
    "WebhookResponse",
    "WebhookServerAdapter",
    "WebhookTransport",
    "build_gateway_session",
    "ed25519_sign",
    "sign_validation_response",
    "verify_webhook_signature",
)


def __getattr__(name: str) -> Any:
    target = _LAZY_EXPORTS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    module = importlib.import_module(module_name, __name__)
    value = getattr(module, attr_name)
    globals()[name] = value
    return value


def __dir__() -> List[str]:
    return sorted(set(globals()) | set(__all__))
