#!/usr/bin/env python3
"""Transport and payload helpers built on top of telebot's rich message types.

The Bot API object schema itself lives in ``telebot.types``; this module only
builds request payloads, performs the HTTP call, and flattens rich messages to
plain text for inspection/logging.
"""

from __future__ import annotations

import copy
from typing import Any

import requests

API_BASE = "https://api.telegram.org/bot"

VALID_BUTTON_STYLES = frozenset({"primary", "success", "danger"})


def _as_dict(value: Any) -> Any:
    """Serialize a telebot Dictionaryable (or return a plain value unchanged)."""
    if hasattr(value, "to_dict"):
        return value.to_dict()
    return value


class _SerializedBlock:
    """Adapts an already-serialized block dict to telebot's to_dict protocol."""

    def __init__(self, data: dict[str, Any]):
        self._data = data

    def to_dict(self) -> dict[str, Any]:
        return self._data


def _serialize_rich_message(rich_message: Any) -> dict[str, Any]:
    # Incoming rich messages are converted back into InputRichMessage objects
    # with raw block dicts; telebot expects Dictionaryable blocks. Wrap those
    # dicts instead of reimplementing the block schema here.
    blocks = getattr(rich_message, "blocks", None)
    if isinstance(blocks, list) and any(not hasattr(b, "to_dict") for b in blocks):
        message = copy.copy(rich_message)
        message.blocks = [
            b if hasattr(b, "to_dict") else _SerializedBlock(b) for b in blocks
        ]
        data = message.to_dict()
    else:
        data = _as_dict(rich_message)
    if isinstance(data, dict):
        return data
    raise TypeError(f"Unsupported rich_message type: {type(rich_message).__name__}")


def send_rich_payload(
    chat_id: int | str,
    rich_message: Any,
    *,
    reply_markup: dict[str, Any] | None = None,
    reply_parameters: dict[str, Any] | None = None,
    message_thread_id: int | None = None,
    disable_notification: bool | None = None,
    protect_content: bool | None = None,
) -> dict[str, Any]:
    """Build a JSON payload dict for Telegram's ``sendRichMessage`` method."""
    payload: dict[str, Any] = {
        "chat_id": chat_id,
        "rich_message": _serialize_rich_message(rich_message),
    }
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    if reply_parameters is not None:
        payload["reply_parameters"] = reply_parameters
    if message_thread_id is not None:
        payload["message_thread_id"] = message_thread_id
    if disable_notification is not None:
        payload["disable_notification"] = disable_notification
    if protect_content is not None:
        payload["protect_content"] = protect_content
    return payload


def edit_rich_payload(
    chat_id: int | str,
    message_id: int,
    rich_message: Any,
    *,
    reply_markup: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a JSON payload dict for ``editMessageText`` with ``rich_message``."""
    payload: dict[str, Any] = {
        "chat_id": chat_id,
        "message_id": message_id,
        "rich_message": _serialize_rich_message(rich_message),
    }
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    return payload


def api_request(
    method: str,
    token: str,
    data: dict[str, Any],
    *,
    tag: str = "bot",
    timeout: int = 10,
) -> dict[str, Any] | None:
    """POST JSON payload to the Telegram Bot API and return parsed JSON."""
    url = f"{API_BASE}{token}/{method}"
    try:
        r = requests.post(url, json=data, timeout=timeout)
        result = r.json()
        if not result.get("ok"):
            print(f"[{tag}] API {method} failed: {result}", flush=True)
        return result
    except Exception as e:
        print(f"[{tag}] API {method} error: {e}", flush=True)
        return None


# ---------------------------------------------------------------------------
# Plain-text extraction helpers (for logging, tests & inspection)
# ---------------------------------------------------------------------------


def rich_text_to_plain(value: Any) -> str:
    """Flatten a RichText value (telebot object, dict, list or str) to text."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    value = _as_dict(value)
    if isinstance(value, (list, tuple)):
        return "".join(rich_text_to_plain(item) for item in value)
    if isinstance(value, dict):
        rtype = value.get("type")
        if rtype == "custom_emoji":
            return value.get("alternative_text", "")
        if rtype == "mathematical_expression":
            return value.get("expression", "")
        if rtype == "button":
            return rich_text_to_plain(value.get("button", {}).get("text"))
        if "text" in value:
            return rich_text_to_plain(value["text"])
        return ""
    return str(value)


def rich_block_to_plain(block: Any) -> str:
    """Flatten an InputRichBlock (telebot object or dict) to plain text."""
    block = _as_dict(block)
    if not isinstance(block, dict):
        return ""
    btype = block.get("type")
    if btype in ("paragraph", "heading", "pre", "footer", "pullquote", "thinking"):
        return rich_text_to_plain(block.get("text"))
    if btype == "mathematical_expression":
        return block.get("expression", "")
    if btype == "divider":
        return "---"
    if btype in ("blockquote", "expandable_blockquote"):
        parts = [rich_block_to_plain(b) for b in block.get("blocks", [])]
        if block.get("text") is not None and not parts:
            parts.append(rich_text_to_plain(block["text"]))
        return "\n".join(p for p in parts if p)
    if btype == "details":
        summary = rich_text_to_plain(block.get("summary"))
        body = "\n".join(
            p for p in (rich_block_to_plain(b) for b in block.get("blocks", [])) if p
        )
        return f"{summary}\n{body}".strip()
    if btype == "list":
        lines = []
        for item in block.get("items", []):
            item_text = "\n".join(
                p for p in (rich_block_to_plain(b) for b in item.get("blocks", [])) if p
            )
            if item_text:
                lines.append(item_text)
        return "\n".join(lines)
    if btype == "table":
        rows = []
        for row in block.get("cells", []):
            cells = [rich_text_to_plain(c.get("text")) for c in row]
            rows.append(" | ".join(cells))
        return "\n".join(rows)
    if btype == "buttons":
        return " ".join(
            rich_text_to_plain(btn.get("text")) for btn in block.get("buttons", [])
        )
    if btype in ("collage", "slideshow"):
        parts = [rich_block_to_plain(b) for b in block.get("blocks", [])]
        cap = block.get("caption")
        if cap:
            parts.append(rich_text_to_plain(cap.get("text")))
        return "\n".join(p for p in parts if p)
    cap = block.get("caption")
    if isinstance(cap, dict):
        return rich_text_to_plain(cap.get("text"))
    return ""


def rich_message_to_plain(rich_message: Any) -> str:
    """Flatten an InputRichMessage or serialized dict to plain text."""
    data = _serialize_rich_message(rich_message)
    if "blocks" in data:
        parts = [rich_block_to_plain(b) for b in data["blocks"]]
        return "\n".join(p for p in parts if p)
    if "markdown" in data:
        return data["markdown"]
    if "html" in data:
        return data["html"]
    return ""
