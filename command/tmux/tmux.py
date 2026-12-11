#!/usr/bin/env python3

import os
import shutil
import subprocess

from telebot.types import (
    InputRichBlockParagraph,
    InputRichBlockPreformatted,
    InputRichBlockSectionHeading,
    InputRichMessage,
    RichTextBold,
    RichTextCode,
)

from command._telegram import (
    api_request,
    edit_rich_payload,
    send_rich_payload,
)

COMMAND = "tmux"
HELP = "Manage tmux sessions"

MAX_OUTPUT_CHARS = 8000


def _api(method, token, data):
    return api_request(method, token, data, tag="tmux")


def _tmux_message(body_blocks):
    return InputRichMessage(
        blocks=[
            InputRichBlockSectionHeading(text=RichTextBold("Tmux Manager"), size=1),
            *body_blocks,
        ],
        skip_entity_detection=True,
    )


def _menu_keyboard():
    return {
        "inline_keyboard": [
            [
                {
                    "text": "Start",
                    "callback_data": "tmux:start",
                    "style": "success",
                },
                {
                    "text": "Stop",
                    "callback_data": "tmux:stop",
                    "style": "danger",
                },
            ],
            [
                {
                    "text": "List",
                    "callback_data": "tmux:list:menu",
                    "style": "primary",
                }
            ],
        ]
    }


def _started_keyboard():
    return {
        "inline_keyboard": [
            [
                {
                    "text": "Stop",
                    "callback_data": "tmux:stop",
                    "style": "danger",
                }
            ],
            [
                {
                    "text": "List",
                    "callback_data": "tmux:list:started",
                    "style": "primary",
                }
            ],
        ]
    }


def _stopped_keyboard():
    return {
        "inline_keyboard": [
            [
                {
                    "text": "List",
                    "callback_data": "tmux:list:stopped",
                    "style": "primary",
                }
            ],
        ]
    }


def _back_keyboard(origin):
    return {
        "inline_keyboard": [
            [
                {
                    "text": "←  Back",
                    "callback_data": f"tmux:back:{origin}",
                    "style": "primary",
                }
            ],
        ]
    }


def run(message, bot_token):
    """Handles /tmux — show interactive menu with buttons."""
    chat_id = message["chat"]["id"]

    if not shutil.which("tmux"):
        rich_msg = _tmux_message([
            InputRichBlockParagraph(
                text=[RichTextCode("tmux"), " is not installed on this system."]
            )
        ])
        _api("sendRichMessage", bot_token, send_rich_payload(chat_id, rich_msg))
        return ""

    rich_msg = _tmux_message([
        InputRichBlockParagraph(text="Manage your tmux sessions.")
    ])
    _api(
        "sendRichMessage",
        bot_token,
        send_rich_payload(chat_id, rich_msg, reply_markup=_menu_keyboard()),
    )
    return ""


def handle_callback(callback_query, bot_token):
    """Handles button clicks from the tmux menu."""
    data = callback_query.get("data", "")
    msg = callback_query.get("message", {})
    chat_id = msg["chat"]["id"]
    message_id = msg["message_id"]
    cb_id = callback_query["id"]

    parts = data.split(":")
    action = parts[1] if len(parts) > 1 else ""
    origin = parts[2] if len(parts) > 2 else "menu"

    rich_msg = None
    keyboard = None

    if action == "start":
        r_check = subprocess.run(
            ["tmux", "list-sessions"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if r_check.returncode == 0:
            sessions = r_check.stdout.strip()[-MAX_OUTPUT_CHARS:]
            blocks = [InputRichBlockParagraph(text="A tmux session is already running.")]
            if sessions:
                blocks.append(InputRichBlockPreformatted(text=sessions))
            rich_msg = _tmux_message(blocks)
            keyboard = _started_keyboard()
        else:
            r = subprocess.run(
                ["tmux", "new-session", "-d"],
                capture_output=True,
                text=True,
                timeout=5,
                cwd=os.path.expanduser("~"),
            )
            if r.returncode == 0:
                rich_msg = _tmux_message([
                    InputRichBlockParagraph(text="✅ Started a new tmux session.")
                ])
            else:
                stderr = r.stderr.strip()[-MAX_OUTPUT_CHARS:]
                blocks = [
                    InputRichBlockParagraph(
                        text="❌ Failed to start a new tmux session."
                    )
                ]
                if stderr:
                    blocks.append(InputRichBlockPreformatted(text=stderr))
                rich_msg = _tmux_message(blocks)
            keyboard = _started_keyboard()

    elif action == "stop":
        r = subprocess.run(
            ["tmux", "kill-server"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if r.returncode == 0:
            rich_msg = _tmux_message([
                InputRichBlockParagraph(text="🛑 Stopped all tmux sessions.")
            ])
        else:
            rich_msg = _tmux_message([
                InputRichBlockParagraph(text="No tmux sessions to stop.")
            ])
        keyboard = _stopped_keyboard()

    elif action == "list":
        r = subprocess.run(
            ["tmux", "list-sessions"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if r.returncode == 0 and r.stdout.strip():
            sessions = r.stdout.strip()[-MAX_OUTPUT_CHARS:]
            rich_msg = _tmux_message([
                InputRichBlockParagraph(text="Active tmux sessions:"),
                InputRichBlockPreformatted(text=sessions),
            ])
        else:
            rich_msg = _tmux_message([
                InputRichBlockParagraph(text="No active tmux sessions.")
            ])
        keyboard = _back_keyboard(origin)

    elif action in ("back", "menu"):
        if origin == "started":
            rich_msg = _tmux_message([
                InputRichBlockParagraph(text="✅ Started a new tmux session.")
            ])
            keyboard = _started_keyboard()
        elif origin == "stopped":
            rich_msg = _tmux_message([
                InputRichBlockParagraph(text="🛑 Stopped all tmux sessions.")
            ])
            keyboard = _stopped_keyboard()
        else:
            rich_msg = _tmux_message([
                InputRichBlockParagraph(text="Manage your tmux sessions.")
            ])
            keyboard = _menu_keyboard()

    if rich_msg is not None:
        _api(
            "editMessageText",
            bot_token,
            edit_rich_payload(chat_id, message_id, rich_msg, reply_markup=keyboard),
        )

    _api(
        "answerCallbackQuery",
        bot_token,
        {"callback_query_id": cb_id},
    )
