# -*- coding: utf-8 -*-
"""QQ 机器人开放平台异步 Python SDK。"""

import importlib
from typing import Any, Dict, List, Tuple


def _attach_default_null_handler() -> None:
    import logging as _stdlib_logging

    logger = _stdlib_logging.getLogger("botpy")
    if not any(isinstance(handler, _stdlib_logging.NullHandler) for handler in logger.handlers):
        logger.addHandler(_stdlib_logging.NullHandler())


_attach_default_null_handler()
del _attach_default_null_handler

_LAZY_EXPORTS: Dict[str, Tuple[str, str]] = {
    "Client": (".client", "Client"),
    "LoggingConfig": (".client", "LoggingConfig"),
    "MediaConfig": (".client", "MediaConfig"),
    "PolicyConfig": (".client", "PolicyConfig"),
    "SessionConfig": (".client", "SessionConfig"),
    "TransportConfig": (".client", "TransportConfig"),
    "BotAPI": (".api", "BotAPI"),
    "BotHttp": (".http", "BotHttp"),
    "Robot": (".robot", "Robot"),
    "Token": (".robot", "Token"),
    "Intents": (".flags", "Intents"),
    "Permission": (".flags", "Permission"),
    "ConfigurationManager": (".configuration", "ConfigurationManager"),
    "ConfigurationSyncError": (".configuration", "ConfigurationSyncError"),
    "Menu": (".configuration", "Menu"),
    "Panel": (".configuration", "Panel"),
    "LoguruHandler": (".logging", "LoguruHandler"),
    "configure_logging": (".logging", "configure_logging"),
    "configure_loguru": (".logging", "configure_loguru"),
    "get_logger": (".logging", "get_logger"),
    "HistoryEntry": (".middleware", "HistoryEntry"),
    "HistoryStore": (".middleware", "HistoryStore"),
    "MemoryHistoryStore": (".middleware", "MemoryHistoryStore"),
    "MemoryRefIndexStore": (".middleware", "MemoryRefIndexStore"),
    "MentionDecision": (".middleware", "MentionDecision"),
    "Middleware": (".middleware", "Middleware"),
    "MiddlewareContext": (".middleware", "MiddlewareContext"),
    "NextCallable": (".middleware", "NextCallable"),
    "ParsedCommand": (".middleware", "ParsedCommand"),
    "RateLimitTier": (".middleware", "RateLimitTier"),
    "RefEntry": (".middleware", "RefEntry"),
    "RefIndexStore": (".middleware", "RefIndexStore"),
    "ResolvedQuote": (".middleware", "ResolvedQuote"),
    "ScopePolicy": (".middleware", "ScopePolicy"),
    "SlashCommand": (".middleware", "SlashCommand"),
    "SlashCommandRouter": (".middleware", "SlashCommandRouter"),
    "access_policy": (".middleware", "access_policy"),
    "concurrency_guard": (".middleware", "concurrency_guard"),
    "content_sanitizer": (".middleware", "content_sanitizer"),
    "create_middleware_context": (".middleware", "create_middleware_context"),
    "envelope_formatter": (".middleware", "envelope_formatter"),
    "error_handler": (".middleware", "error_handler"),
    "history_buffer": (".middleware", "history_buffer"),
    "mention_gate": (".middleware", "mention_gate"),
    "message_filter": (".middleware", "message_filter"),
    "quote_ref": (".middleware", "quote_ref"),
    "rate_limiter": (".middleware", "rate_limiter"),
    "resolve_policy": (".middleware", "resolve_policy"),
    "run_middleware_chain": (".middleware", "run_middleware_chain"),
    "slash_command": (".middleware", "slash_command"),
    "typing_indicator": (".middleware", "typing_indicator"),
    "DEFAULT_KV_MAX_SIZE": (".storage", "DEFAULT_KV_MAX_SIZE"),
    "FileKVStore": (".storage", "FileKVStore"),
    "JsonFileKVStore": (".storage", "JsonFileKVStore"),
    "KVHistoryStore": (".storage", "KVHistoryStore"),
    "KVRefIndexStore": (".storage", "KVRefIndexStore"),
    "KVSessionStore": (".storage", "KVSessionStore"),
    "KVStore": (".storage", "KVStore"),
    "MemoryKVStore": (".storage", "MemoryKVStore"),
}

_LAZY_SUBMODULES = frozenset({"logging"})

__all__ = tuple(sorted((*_LAZY_EXPORTS.keys(), "logger")))


def __getattr__(name: str) -> Any:
    if name == "logger":
        logging_mod = importlib.import_module(".logging", __name__)
        value = logging_mod.get_logger()
        globals()[name] = value
        return value
    if name in _LAZY_SUBMODULES:
        module = importlib.import_module(f".{name}", __name__)
        globals()[name] = module
        return module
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
