"""Token counting (LLM fundamentals).

gpt-4.1 / gpt-4o use the `o200k_base` encoding. The Docker image pre-downloads it at build time
(TIKTOKEN_CACHE_DIR) so no network call is needed at runtime. If it is unavailable we fall back
to a ~4 characters/token estimate and say so in /ai/config.
"""
from __future__ import annotations

import logging
import os

logger = logging.getLogger("tokens")
_enc = None
MODE = "estimate"

try:  # pragma: no cover - depends on environment
    import tiktoken

    _enc = tiktoken.get_encoding(os.getenv("TOKENIZER_ENCODING", "o200k_base"))
    MODE = f"tiktoken:{_enc.name}"
except Exception as exc:  # pragma: no cover
    logger.warning("tiktoken unavailable (%s); using 4-chars-per-token estimate", exc)


def count(text: str) -> int:
    if not text:
        return 0
    if _enc is not None:
        return len(_enc.encode(text, disallowed_special=()))
    return max(1, (len(text) + 3) // 4)


def encode(text: str) -> list:
    if _enc is not None:
        return _enc.encode(text, disallowed_special=())
    # fallback "tokens" = 4-char slices (keeps chunking logic identical)
    return [text[i:i + 4] for i in range(0, len(text), 4)]


def decode(tokens: list) -> str:
    if _enc is not None:
        return _enc.decode(tokens)
    return "".join(tokens)


def truncate(text: str, max_tokens: int) -> tuple[str, bool]:
    toks = encode(text)
    if len(toks) <= max_tokens:
        return text, False
    return decode(toks[:max_tokens]), True
