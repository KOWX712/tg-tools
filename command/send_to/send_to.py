#!/usr/bin/env python3

import json
import os
import threading

from telebot.types import (
    InputRichBlockParagraph,
    InputRichBlockSectionHeading,
    InputRichMessage,
    RichTextBold,
)

from command._telegram import (
    api_request,
    edit_rich_payload,
    send_rich_payload,
)

COMMAND = "send_to"
HELP = "Send a message to connected channel"

_pending = {}
_lock = threading.Lock()

_SCRIPT_DIR = os.path.dirname(os.path.realpath(__file__))
_PROJECT_ROOT = os.path.dirname(os.path.dirname(_SCRIPT_DIR))
CHAT_FILE = os.path.join(_PROJECT_ROOT, "chat.json")


def _api(method, token, data):
    return api_request(method, token, data, tag="send_to")


def _load_chats():
    if not os.path.exists(CHAT_FILE):
        return {"chats": []}
    try:
        with open(CHAT_FILE, "r") as f:
            return json.load(f)
    except (json.JSONDecodeError, Exception) as e:
        print(f"[send_to] Failed to load chat.json: {e}", flush=True)
        return {"chats": []}


def _send_to_message(body_blocks, *, skip_entity_detection=True):
    return InputRichMessage(
        blocks=[
            InputRichBlockSectionHeading(text=RichTextBold("Send To"), size=1),
            *body_blocks,
        ],
        skip_entity_detection=skip_entity_detection,
    )


def run(message, bot_token):
    chat_id = message["chat"]["id"]

    reply = message.get("reply_to_message")
    if not reply:
        rich_msg = _send_to_message(
            [InputRichBlockParagraph(text="Reply to a message with /send_to.")],
            skip_entity_detection=False,
        )
        _api("sendRichMessage", bot_token, send_rich_payload(chat_id, rich_msg))
        return ""

    data = _load_chats()
    if not data["chats"]:
        rich_msg = _send_to_message(
            [
                InputRichBlockParagraph(
                    text="No connected chats. Use /connect first."
                )
            ],
            skip_entity_detection=False,
        )
        _api("sendRichMessage", bot_token, send_rich_payload(chat_id, rich_msg))
        return ""

    with _lock:
        pending = {
            "reply_chat_id": chat_id,
            "reply_message_id": reply["message_id"],
        }
        if "reply_markup" in reply:
            pending["reply_markup"] = reply["reply_markup"]
        _pending[chat_id] = pending

    keyboard = [
        [
            {
                "text": c["name"],
                "callback_data": f"send_to:{c['id']}",
                "style": "primary",
            }
        ]
        for c in data["chats"]
    ]
    keyboard.append([{"text": "Cancel", "callback_data": "send_to:cancel"}])

    rich_msg = _send_to_message([
        InputRichBlockParagraph(text="Select a channel or group to send to:")
    ])
    _api(
        "sendRichMessage",
        bot_token,
        send_rich_payload(
            chat_id, rich_msg, reply_markup={"inline_keyboard": keyboard}
        ),
    )
    return ""


def handle_callback(callback_query, bot_token):
    data = callback_query.get("data", "")
    msg = callback_query.get("message", {})
    chat_id = msg.get("chat", {}).get("id")
    message_id = msg.get("message_id")
    cb_id = callback_query["id"]

    if data == "send_to:cancel":
        with _lock:
            _pending.pop(chat_id, None)
        rich_msg = _send_to_message([InputRichBlockParagraph(text="Cancelled.")])
        _api(
            "editMessageText",
            bot_token,
            edit_rich_payload(chat_id, message_id, rich_msg),
        )
        _api("answerCallbackQuery", bot_token, {"callback_query_id": cb_id})
        return

    if data.startswith("send_to:"):
        target_id_str = data.split(":", 1)[1]
        try:
            target_id = int(target_id_str)
        except ValueError:
            _api(
                "answerCallbackQuery",
                bot_token,
                {
                    "callback_query_id": cb_id,
                    "text": "Invalid target",
                    "show_alert": True,
                },
            )
            return

        with _lock:
            pending = _pending.pop(chat_id, None)

        if not pending:
            _api(
                "answerCallbackQuery",
                bot_token,
                {
                    "callback_query_id": cb_id,
                    "text": "Session expired. Try /send_to again.",
                    "show_alert": True,
                },
            )
            return

        copy_payload = {
            "chat_id": target_id,
            "from_chat_id": pending["reply_chat_id"],
            "message_id": pending["reply_message_id"],
        }
        target_name = f"Chat {target_id}"
        chats_data = _load_chats()
        for c in chats_data["chats"]:
            if c["id"] == target_id:
                target_name = c.get("name", target_name)
                if c.get("message_thread_id"):
                    copy_payload["message_thread_id"] = c["message_thread_id"]
                break

        result = _api("copyMessage", bot_token, copy_payload)

        if result and result.get("ok"):
            # copyMessage drops reply_markup; re-attach it if the source had one
            if "reply_markup" in pending:
                sent_msg_id = result["result"]["message_id"]
                _api(
                    "editMessageReplyMarkup",
                    bot_token,
                    {
                        "chat_id": target_id,
                        "message_id": sent_msg_id,
                        "reply_markup": pending["reply_markup"],
                    },
                )
            rich_msg = _send_to_message([
                InputRichBlockParagraph(
                    text=["✅ Sent to ", RichTextBold(target_name), "!"]
                )
            ])
            _api(
                "editMessageText",
                bot_token,
                edit_rich_payload(chat_id, message_id, rich_msg),
            )
        else:
            rich_msg = _send_to_message([
                InputRichBlockParagraph(
                    text=[
                        "❌ Failed to send to ",
                        RichTextBold(target_name),
                        ". Make sure the bot is a member of the target chat.",
                    ]
                )
            ])
            _api(
                "editMessageText",
                bot_token,
                edit_rich_payload(chat_id, message_id, rich_msg),
            )

        _api("answerCallbackQuery", bot_token, {"callback_query_id": cb_id})
