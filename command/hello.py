#!/usr/bin/env python3

from telebot.types import InputRichBlockParagraph, InputRichMessage

from command._telegram import api_request, send_rich_payload

COMMAND = "hello"
HELP = "Send a greeting"


def _api(method, token, data):
    return api_request(method, token, data, tag="hello")


def run(message: dict, bot_token: str) -> str:
    """Handles the /hello command using the Rich Message API."""
    chat_id = message["chat"]["id"]
    rich_msg = InputRichMessage(
        blocks=[InputRichBlockParagraph(text="hi")],
        skip_entity_detection=True,
    )
    _api("sendRichMessage", bot_token, send_rich_payload(chat_id, rich_msg))
    return ""
