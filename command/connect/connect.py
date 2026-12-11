#!/usr/bin/env python3

from datetime import datetime, timezone
import json
import os
import threading

from telebot.types import (
    InputRichBlockFooter,
    InputRichBlockParagraph,
    InputRichBlockSectionHeading,
    InputRichBlockTable,
    InputRichMessage,
    RichBlockTableCell,
    RichTextBold,
    RichTextCode,
)

from command._telegram import (
    api_request,
    edit_rich_payload,
    send_rich_payload,
)

COMMAND = "connect"
HELP = "Connect to a channel or group"

_pending = set()
_pending_thread = {}
_lock = threading.Lock()

_SCRIPT_DIR = os.path.dirname(os.path.realpath(__file__))
_PROJECT_ROOT = os.path.dirname(os.path.dirname(_SCRIPT_DIR))
CHAT_FILE = os.path.join(_PROJECT_ROOT, "chat.json")


def _api(method, token, data):
    return api_request(method, token, data, tag="connect")


def _load_chats():
    if not os.path.exists(CHAT_FILE):
        return {"chats": []}
    try:
        with open(CHAT_FILE, "r") as f:
            return json.load(f)
    except (json.JSONDecodeError, Exception) as e:
        print(f"[connect] Failed to load chat.json: {e}", flush=True)
        return {"chats": []}


def _save_chats(data):
    try:
        with open(CHAT_FILE, "w") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        return True
    except Exception as e:
        print(f"[connect] Failed to save chat.json: {e}", flush=True)
        return False


def _connect_message(title, body_blocks, *, skip_entity_detection=True):
    return InputRichMessage(
        blocks=[
            InputRichBlockSectionHeading(text=RichTextBold(title), size=1),
            *body_blocks,
        ],
        skip_entity_detection=skip_entity_detection,
    )


def _management_message(data=None):
    if data is None:
        data = _load_chats()
    chats = data.get("chats", [])
    if not chats:
        return _connect_message(
            "Connected Chats",
            [InputRichBlockParagraph(text="No connected chats yet.")],
        )

    rows = [
        [
            RichBlockTableCell(
                text=RichTextBold("Chat"),
                align="left",
                valign="middle",
                is_header=True,
            ),
            RichBlockTableCell(
                text=RichTextBold("Type"),
                align="left",
                valign="middle",
                is_header=True,
            ),
            RichBlockTableCell(
                text=RichTextBold("Thread"),
                align="right",
                valign="middle",
                is_header=True,
            ),
        ]
    ]
    for c in chats:
        name = c.get("name", f"Chat {c['id']}")
        ctype = c.get("type", "unknown")
        thread_id = c.get("message_thread_id")
        thread_cell = RichTextCode(str(thread_id)) if thread_id is not None else "—"
        rows.append([
            RichBlockTableCell(text=RichTextBold(name), align="left", valign="middle"),
            RichBlockTableCell(text=RichTextCode(ctype), align="left", valign="middle"),
            RichBlockTableCell(text=thread_cell, align="right", valign="middle"),
        ])

    return _connect_message(
        "Connected Chats",
        [
            InputRichBlockTable(
                cells=rows,
                is_bordered=True,
                is_striped=True,
                is_compact=True,
            ),
            InputRichBlockFooter(
                text="Tap a chat below to remove it, or add a new one."
            ),
        ],
    )


def _cancel_keyboard():
    return {
        "inline_keyboard": [
            [
                {
                    "text": "Cancel",
                    "callback_data": "connect:cancel",
                }
            ]
        ]
    }


def _management_keyboard(data=None):
    if data is None:
        data = _load_chats()
    keyboard = []
    for c in data["chats"]:
        name = c.get("name", f"Chat {c['id']}")
        keyboard.append([
            {"text": f"✕ {name}", "callback_data": f"connect:remove:{c['id']}"}
        ])
    keyboard.append([
        {"text": "Add new", "callback_data": "connect:add", "style": "primary"}
    ])
    keyboard.append([{"text": "Cancel", "callback_data": "connect:cancel"}])
    return {"inline_keyboard": keyboard}


def run(message, bot_token):
    """Handles /connect — shows management UI or forward prompt."""
    chat_id = message["chat"]["id"]
    data = _load_chats()

    if data["chats"]:
        _api(
            "sendRichMessage",
            bot_token,
            send_rich_payload(
                chat_id,
                _management_message(data),
                reply_markup=_management_keyboard(data),
            ),
        )
    else:
        with _lock:
            _pending.add(chat_id)
        rich_msg = _connect_message(
            "Connect Chat",
            [
                InputRichBlockParagraph(
                    text="Forward a message from a channel or group to connect it."
                )
            ],
        )
        _api(
            "sendRichMessage",
            bot_token,
            send_rich_payload(chat_id, rich_msg, reply_markup=_cancel_keyboard()),
        )
    return ""


def handle_callback(callback_query, bot_token):
    """Handles Cancel, Add, Remove, and Set Thread button presses."""
    data = callback_query.get("data", "")
    msg = callback_query.get("message", {})
    chat_id = msg.get("chat", {}).get("id")
    message_id = msg.get("message_id")
    cb_id = callback_query["id"]

    parts = data.split(":", 2)
    if len(parts) < 2 or parts[0] != "connect":
        return

    action = parts[1]

    if action == "cancel":
        with _lock:
            _pending.discard(chat_id)
            _pending_thread.pop(chat_id, None)
        rich_msg = _connect_message(
            "Connect Chat",
            [InputRichBlockParagraph(text="Cancelled.")],
        )
        _api(
            "editMessageText",
            bot_token,
            edit_rich_payload(chat_id, message_id, rich_msg),
        )

    elif action == "add":
        with _lock:
            _pending.add(chat_id)
        rich_msg = _connect_message(
            "Connect Chat",
            [
                InputRichBlockParagraph(
                    text="Forward a message from a channel or group to connect it."
                )
            ],
        )
        _api(
            "editMessageText",
            bot_token,
            edit_rich_payload(
                chat_id, message_id, rich_msg, reply_markup=_cancel_keyboard()
            ),
        )

    elif action == "remove":
        if len(parts) < 3:
            _api("answerCallbackQuery", bot_token, {"callback_query_id": cb_id})
            return
        try:
            target_id = int(parts[2])
        except ValueError:
            _api("answerCallbackQuery", bot_token, {"callback_query_id": cb_id})
            return
        chats_data = _load_chats()
        name = f"Chat {target_id}"
        for c in chats_data["chats"]:
            if c["id"] == target_id:
                name = c.get("name", name)
                break
        rich_msg = _connect_message(
            "Remove Chat",
            [InputRichBlockParagraph(text=["Remove ", RichTextBold(name), "?"])],
        )
        _api(
            "editMessageText",
            bot_token,
            edit_rich_payload(
                chat_id,
                message_id,
                rich_msg,
                reply_markup={
                    "inline_keyboard": [
                        [
                            {
                                "text": "Yes",
                                "callback_data": f"connect:confirm_remove:{target_id}",
                                "style": "danger",
                            },
                            {
                                "text": "No",
                                "callback_data": "connect:cancel_remove",
                            },
                        ]
                    ]
                },
            ),
        )

    elif action == "confirm_remove":
        if len(parts) < 3:
            _api("answerCallbackQuery", bot_token, {"callback_query_id": cb_id})
            return
        try:
            target_id = int(parts[2])
        except ValueError:
            _api("answerCallbackQuery", bot_token, {"callback_query_id": cb_id})
            return
        chats_data = _load_chats()
        removed_name = f"Chat {target_id}"
        for c in chats_data["chats"]:
            if c["id"] == target_id:
                removed_name = c.get("name", removed_name)
                break
        chats_data["chats"] = [
            c for c in chats_data["chats"] if c["id"] != target_id
        ]
        _save_chats(chats_data)
        rich_msg = _connect_message(
            "Connected Chats",
            [
                InputRichBlockParagraph(
                    text=["✅ Removed ", RichTextBold(removed_name), "."]
                )
            ],
        )
        _api(
            "editMessageText",
            bot_token,
            edit_rich_payload(chat_id, message_id, rich_msg),
        )

    elif action == "cancel_remove":
        chats_data = _load_chats()
        _api(
            "editMessageText",
            bot_token,
            edit_rich_payload(
                chat_id,
                message_id,
                _management_message(chats_data),
                reply_markup=_management_keyboard(chats_data),
            ),
        )

    elif action == "set_thread":
        if len(parts) < 3:
            _api("answerCallbackQuery", bot_token, {"callback_query_id": cb_id})
            return
        try:
            target_id = int(parts[2])
        except ValueError:
            _api("answerCallbackQuery", bot_token, {"callback_query_id": cb_id})
            return
        with _lock:
            _pending_thread[chat_id] = target_id
        rich_msg = _connect_message(
            "Set Thread ID",
            [
                InputRichBlockParagraph(
                    text="Send the numeric thread/topic ID for this chat."
                )
            ],
        )
        _api(
            "editMessageText",
            bot_token,
            edit_rich_payload(
                chat_id, message_id, rich_msg, reply_markup=_cancel_keyboard()
            ),
        )

    _api("answerCallbackQuery", bot_token, {"callback_query_id": cb_id})


def _extract_source_chat(message):
    """Extract the source chat from a forwarded message.

    Tries forward_from_chat first (channels, supergroups),
    then falls back to forward_origin for group forwards.
    Returns (chat_id, chat_name, chat_type) or (None, None, None).
    """
    forward_chat = message.get("forward_from_chat")
    if not forward_chat:
        forward_origin = message.get("forward_origin")
        if forward_origin:
            otype = forward_origin.get("type")
            if otype == "chat":
                forward_chat = forward_origin.get("sender_chat")
            elif otype == "channel":
                forward_chat = forward_origin.get("chat")

    if not forward_chat:
        return None, None, None

    chat_id = forward_chat["id"]
    chat_name = (
        forward_chat.get("title")
        or forward_chat.get("username")
        or f"Chat {chat_id}"
    )
    chat_type = forward_chat.get("type", "unknown")
    return chat_id, chat_name, chat_type


def handle_forwarded(message, bot_token):
    """Extract chat info from a forwarded message and save to chat.json.

    Returns True if the message was consumed (pending connect was active),
    False otherwise.
    """
    chat_id = message["chat"]["id"]

    with _lock:
        if chat_id not in _pending:
            return False
        _pending.discard(chat_id)

    target_id, target_name, target_type = _extract_source_chat(message)
    if not target_id:
        rich_msg = _connect_message(
            "Connect Chat",
            [
                InputRichBlockParagraph(
                    text=(
                        "That doesn't look like a forwarded message from a "
                        "channel or group. Send /connect to try again."
                    )
                )
            ],
            skip_entity_detection=False,
        )
        _api("sendRichMessage", bot_token, send_rich_payload(chat_id, rich_msg))
        return True

    if target_type not in ("channel", "group", "supergroup"):
        rich_msg = _connect_message(
            "Connect Chat",
            [
                InputRichBlockParagraph(
                    text=[
                        "Unsupported chat type: ",
                        RichTextBold(target_type),
                        ". Please forward a message from a channel or group.",
                    ]
                )
            ],
        )
        _api("sendRichMessage", bot_token, send_rich_payload(chat_id, rich_msg))
        return True

    data = _load_chats()
    existing = None
    for c in data["chats"]:
        if c["id"] == target_id:
            existing = c
            break

    if existing:
        existing["name"] = target_name
        existing["type"] = target_type
    else:
        entry = {
            "id": target_id,
            "name": target_name,
            "type": target_type,
            "added_at": datetime.now(timezone.utc).isoformat(),
        }
        if target_type == "supergroup":
            entry["message_thread_id"] = None
        data["chats"].append(entry)

    if _save_chats(data):
        rich_msg = _connect_message(
            "Connected",
            [
                InputRichBlockParagraph(
                    text=[
                        "✅ Connected to ",
                        RichTextBold(target_name),
                        " (",
                        RichTextCode(target_type),
                        ")",
                    ]
                ),
                InputRichBlockFooter(
                    text=["Chat ID: ", RichTextCode(str(target_id))]
                ),
            ],
        )
        reply_markup = None
        if target_type == "supergroup":
            reply_markup = {
                "inline_keyboard": [
                    [
                        {
                            "text": "Set Thread ID",
                            "callback_data": f"connect:set_thread:{target_id}",
                            "style": "primary",
                        }
                    ]
                ]
            }
        _api(
            "sendRichMessage",
            bot_token,
            send_rich_payload(chat_id, rich_msg, reply_markup=reply_markup),
        )
    else:
        rich_msg = _connect_message(
            "Connect Chat",
            [
                InputRichBlockParagraph(
                    text="❌ Failed to save chat info. Check logs."
                )
            ],
        )
        _api("sendRichMessage", bot_token, send_rich_payload(chat_id, rich_msg))

    return True


def handle_plain_text(message, bot_token):
    """Handles plain text input for thread ID setting."""
    chat_id = message["chat"]["id"]
    text = message.get("text", "").strip()

    with _lock:
        target_id = _pending_thread.pop(chat_id, None)

    if not target_id:
        return False

    if text.lower() == "/cancel":
        rich_msg = _connect_message(
            "Set Thread ID",
            [InputRichBlockParagraph(text="Cancelled.")],
        )
        _api("sendRichMessage", bot_token, send_rich_payload(chat_id, rich_msg))
        return True

    try:
        thread_id = int(text)
    except ValueError:
        with _lock:
            _pending_thread[chat_id] = target_id
        rich_msg = _connect_message(
            "Set Thread ID",
            [
                InputRichBlockParagraph(
                    text="Invalid thread ID. Send a numeric ID or tap Cancel."
                )
            ],
        )
        _api(
            "sendRichMessage",
            bot_token,
            send_rich_payload(chat_id, rich_msg, reply_markup=_cancel_keyboard()),
        )
        return True

    data = _load_chats()
    for c in data["chats"]:
        if c["id"] == target_id:
            c["message_thread_id"] = thread_id
            break
    _save_chats(data)

    rich_msg = _connect_message(
        "Set Thread ID",
        [
            InputRichBlockParagraph(
                text=["✅ Thread ID set to ", RichTextCode(str(thread_id)), "."]
            )
        ],
    )
    _api("sendRichMessage", bot_token, send_rich_payload(chat_id, rich_msg))
    return True
