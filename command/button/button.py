#!/usr/bin/env python3

import re

from telebot.types import (
    InputRichBlockBlockQuotation,
    InputRichBlockExpandableBlockQuotation,
    InputRichBlockParagraph,
    InputRichBlockPreformatted,
    InputRichBlockSectionHeading,
    InputRichMessage,
    RichTextBold,
    RichTextCode,
    RichTextCustomEmoji,
    RichTextDateTime,
    RichTextItalic,
    RichTextSpoiler,
    RichTextStrikethrough,
    RichTextTextMention,
    RichTextUnderline,
    RichTextUrl,
    User,
)

from command._telegram import (
    VALID_BUTTON_STYLES,
    api_request,
    rich_message_to_plain,
    send_rich_payload,
)

COMMAND = "button"
HELP = "Create message with inline buttons"

# Pattern: [Text](buttonurl[#style]://URL[:same])
# Groups: (1)label (2)style (3)url (4):same
BUTTON_PATTERN = re.compile(
    r"\[([^\]]+)\]\(buttonurl(?:#(\w+))?://(.+?)(:same)?\)"
)

# Detect Telegram Rich Markdown syntax in raw text (GFM + Telegram extensions)
_RICH_MD_PATTERNS = (
    re.compile(r"\*\*(.+?)\*\*", re.S),
    re.compile(r"__(.+?)__", re.S),
    re.compile(r"(?<!\*)\*(?!\*)([^\s*][^*]*?)(?<!\*)\*(?!\*)"),
    re.compile(r"~~(.+?)~~"),
    re.compile(r"==(.+?)=="),
    re.compile(r"\|\|(.+?)\|\|"),
    re.compile(r"`[^`]+`"),
    re.compile(r"```", re.M),
    re.compile(r"\[([^\]]+)\]\((https?://[^)]+|mailto:[^)]+|tel:[^)]+|tg://[^)]+)\)"),
    re.compile(r"^#{1,6}\s+\S", re.M),
    re.compile(r"^>\s?\S", re.M),
    re.compile(r"^(?:[-*+]|\d+\.)\s+\S", re.M),
    re.compile(r"^-{3,}\s*$", re.M),
    re.compile(r"^\|.+\|\s*$", re.M),
    re.compile(r"<(?:b|i|u|s|code|pre|mark|sub|sup|tg-spoiler|details|blockquote)\b", re.I),
)

_BLOCK_ENTITY_TYPES = frozenset({"pre", "blockquote", "expandable_blockquote"})
_FORMATTING_ENTITY_TYPES = frozenset({
    "bold",
    "italic",
    "underline",
    "strikethrough",
    "spoiler",
    "code",
    "pre",
    "text_link",
    "text_mention",
    "blockquote",
    "expandable_blockquote",
    "custom_emoji",
    "date_time",
})


def _api(method, token, data):
    return api_request(method, token, data, tag="button")


# ---------------------------------------------------------------------------
# UTF-16 offset conversion & pattern stripping
# ---------------------------------------------------------------------------


def _utf16_to_py_offsets(text: str) -> list[int]:
    """Map each UTF-16 code-unit index (0..utf16_len) to a Python str index."""
    mapping: list[int] = []
    for py_idx, ch in enumerate(text):
        units = len(ch.encode("utf-16-le")) // 2
        for _ in range(units):
            mapping.append(py_idx)
    mapping.append(len(text))
    return mapping


def _entities_to_py_spans(text: str, entities: list[dict]) -> list[dict]:
    """Convert Telegram UTF-16 entity offsets/lengths to Python char spans."""
    if not entities:
        return []
    u16_map = _utf16_to_py_offsets(text)
    max_u16 = len(u16_map) - 1
    converted = []
    for ent in entities:
        u_start = min(max(int(ent.get("offset", 0)), 0), max_u16)
        u_end = min(max(u_start + int(ent.get("length", 0)), u_start), max_u16)
        py_start = u16_map[u_start]
        py_end = u16_map[u_end]
        if py_end > py_start:
            converted.append({**ent, "start": py_start, "end": py_end})
    return converted


def _strip_spans_with_entities(
    text: str,
    py_entities: list[dict],
    pattern: re.Pattern,
    prefix_cut: int = 0,
) -> tuple[str, list[dict]]:
    """Remove `prefix_cut` leading chars and all `pattern` matches from `text`.

    Also removes blank lines that contained only button definitions and trims
    leading/trailing whitespace, remapping all surviving entity spans exactly.
    """
    n = len(text)
    keep = [True] * n

    for i in range(min(prefix_cut, n)):
        keep[i] = False

    removals: list[tuple[int, int]] = []
    if prefix_cut > 0:
        removals.append((0, min(prefix_cut, n)))

    for m in pattern.finditer(text, pos=min(prefix_cut, n)):
        removals.append((m.start(), m.end()))
        for i in range(m.start(), m.end()):
            keep[i] = False

    # Drop lines that had a button match and contain nothing else besides spaces.
    line_start = 0
    for line in text.splitlines(keepends=True):
        line_end = line_start + len(line)
        line_no_nl = line.rstrip("\r\n")
        content_end = line_start + len(line_no_nl)
        has_removed = any(
            not keep[i] for i in range(max(line_start, prefix_cut), content_end)
        )
        all_blank_left = all(
            (not keep[i]) or text[i].isspace()
            for i in range(line_start, content_end)
        )
        if has_removed and all_blank_left:
            for i in range(line_start, line_end):
                keep[i] = False
        line_start = line_end

    # Trim leading and trailing whitespace from kept characters.
    lo = 0
    while lo < n and (not keep[lo] or text[lo].isspace()):
        keep[lo] = False
        lo += 1
    hi = n - 1
    while hi >= lo and (not keep[hi] or text[hi].isspace()):
        keep[hi] = False
        hi -= 1

    # Prefix sum of kept characters: prefix[i] = index in cleaned text.
    prefix = [0] * (n + 1)
    chars: list[str] = []
    for i, ch in enumerate(text):
        if keep[i]:
            chars.append(ch)
            prefix[i + 1] = prefix[i] + 1
        else:
            prefix[i + 1] = prefix[i]

    cleaned = "".join(chars)

    adjusted: list[dict] = []
    for ent in py_entities:
        start = ent["start"]
        end = ent["end"]
        overlaps = any(start < rm_end and end > rm_start for rm_start, rm_end in removals)
        if overlaps:
            continue
        new_start = prefix[start]
        new_end = prefix[end]
        if new_end > new_start:
            adjusted.append({
                **ent,
                "start": new_start,
                "end": new_end,
            })

    return cleaned, adjusted


# ---------------------------------------------------------------------------
# Telegram Entity Tree -> Native InputRichMessage blocks
# ---------------------------------------------------------------------------


def _simplify_rich_text(parts: list) -> object:
    """Merge adjacent strings and unwrap single-element RichText lists."""
    merged: list = []
    for item in parts:
        if item is None or item == "":
            continue
        if isinstance(item, list):
            for sub in item:
                if sub is None or sub == "":
                    continue
                if isinstance(sub, str) and merged and isinstance(merged[-1], str):
                    merged[-1] += sub
                else:
                    merged.append(sub)
        elif isinstance(item, str) and merged and isinstance(merged[-1], str):
            merged[-1] += item
        else:
            merged.append(item)
    if not merged:
        return ""
    if len(merged) == 1:
        return merged[0]
    return merged


def _build_entity_tree(entities: list[dict]) -> dict:
    """Build a strictly nested tree from Python-span entities.

    Partially overlapping entities are split at parent boundaries so every
    character in the source text is rendered exactly once.
    """
    # Filter to entities that carry explicit formatting (plain URL/mention/etc.
    # are auto-detected by Telegram Rich Messages).
    relevant = [e for e in entities if e.get("type") in _FORMATTING_ENTITY_TYPES]
    pending = sorted(relevant, key=lambda e: (e["start"], -(e["end"] - e["start"])))

    root: dict = {"type": "_root", "start": 0, "end": 0, "children": []}
    stack = [root]

    i = 0
    while i < len(pending):
        ent = pending[i]
        i += 1
        ent_start = ent["start"]
        ent_end = ent["end"]
        if ent_end <= ent_start:
            continue

        # Pop ancestors that ended at or before ent_start.
        while len(stack) > 1 and ent_start >= stack[-1]["end"]:
            stack.pop()

        # If ent crosses the current parent's right edge, split it cleanly.
        if len(stack) > 1 and ent_end > stack[-1]["end"]:
            split_at = stack[-1]["end"]
            left_ent = {**ent, "end": split_at}
            right_ent = {**ent, "start": split_at}
            # Insert right_ent back in sorted order.
            j = i
            while j < len(pending) and (
                pending[j]["start"],
                -(pending[j]["end"] - pending[j]["start"]),
            ) < (right_ent["start"], -(right_ent["end"] - right_ent["start"])):
                j += 1
            pending.insert(j, right_ent)
            ent = left_ent
            ent_end = split_at

        # Avoid overlapping with the previous sibling if malformed input occurs.
        siblings = stack[-1]["children"]
        if siblings and ent_start < siblings[-1]["end"]:
            if ent_end <= siblings[-1]["end"]:
                continue
            ent = {**ent, "start": siblings[-1]["end"]}
            ent_start = ent["start"]

        node = {**ent, "children": []}
        siblings.append(node)
        stack.append(node)

    return root


def _wrap_inline_entity(text: str, node: dict, inner) -> object:
    etype = node["type"]
    if etype == "bold":
        return RichTextBold(inner)
    if etype == "italic":
        return RichTextItalic(inner)
    if etype == "underline":
        return RichTextUnderline(inner)
    if etype == "strikethrough":
        return RichTextStrikethrough(inner)
    if etype == "spoiler":
        return RichTextSpoiler(inner)
    if etype == "code":
        return RichTextCode(inner)
    if etype == "pre":
        return RichTextCode(inner)
    if etype == "text_link":
        return RichTextUrl(inner, node.get("url", ""))
    if etype == "text_mention":
        user = node.get("user")
        if isinstance(user, dict) and "id" in user:
            try:
                return RichTextTextMention(inner, User.de_json(user))
            except Exception:
                return inner
        return inner
    if etype == "custom_emoji":
        cid = node.get("custom_emoji_id")
        if cid:
            alt = text[node["start"]:node["end"]] or "⭐"
            return RichTextCustomEmoji(str(cid), alt)
        return inner
    if etype == "date_time":
        unix_time = node.get("unix_time")
        if unix_time is not None:
            return RichTextDateTime(
                inner,
                int(unix_time),
                node.get("date_time_format") or "",
            )
        return inner
    return inner


def _render_inline_range(text: str, start: int, end: int, children: list[dict]):
    """Render a span and its inline children to a RichText value."""
    parts: list = []
    pos = start
    for child in children:
        cstart, cend = child["start"], child["end"]
        if cstart > pos:
            parts.append(text[pos:cstart])
        inner = _render_inline_range(text, cstart, cend, child.get("children", []))
        parts.append(_wrap_inline_entity(text, child, inner))
        pos = cend
    if pos < end:
        parts.append(text[pos:end])
    return _simplify_rich_text(parts)


def _split_inline_run_into_paragraphs(
    text: str, start: int, end: int, children: list[dict]
) -> list[InputRichBlockParagraph]:
    """Convert an inline text+children range into one or more paragraphs.

    Splits on top-level blank lines (`\\n\\n`) that lie outside inline children.
    """
    blocks: list[InputRichBlockParagraph] = []
    current_parts: list = []

    def _flush():
        nonlocal current_parts
        # Trim leading/trailing newlines on paragraph boundaries.
        while current_parts and isinstance(current_parts[0], str):
            stripped = current_parts[0].lstrip("\n")
            if stripped:
                current_parts[0] = stripped
                break
            current_parts.pop(0)
        while current_parts and isinstance(current_parts[-1], str):
            stripped = current_parts[-1].rstrip("\n")
            if stripped:
                current_parts[-1] = stripped
                break
            current_parts.pop()
        if current_parts:
            rt = _simplify_rich_text(current_parts)
            if rt != "":
                blocks.append(InputRichBlockParagraph(text=rt))
        current_parts = []

    def _append_plain(chunk: str):
        if "\n\n" not in chunk:
            if chunk:
                current_parts.append(chunk)
            return
        segments = re.split(r"\n{2,}", chunk)
        for idx, seg in enumerate(segments):
            if idx > 0:
                _flush()
            if seg:
                current_parts.append(seg)

    pos = start
    for child in children:
        cstart, cend = child["start"], child["end"]
        if cstart > pos:
            _append_plain(text[pos:cstart])
        inner = _render_inline_range(text, cstart, cend, child.get("children", []))
        current_parts.append(_wrap_inline_entity(text, child, inner))
        pos = cend
    if pos < end:
        _append_plain(text[pos:end])

    _flush()
    return blocks


def _entities_to_rich_blocks(text: str, py_entities: list[dict]) -> list:
    """Convert cleaned text + Python-span entities to InputRichBlock list."""
    if not text:
        return [InputRichBlockParagraph(text=".")]

    tree = _build_entity_tree(py_entities)
    blocks: list = []
    inline_children: list[dict] = []
    run_start = 0

    for child in tree["children"]:
        if child["type"] in _BLOCK_ENTITY_TYPES:
            if child["start"] > run_start or inline_children:
                blocks.extend(
                    _split_inline_run_into_paragraphs(
                        text, run_start, child["start"], inline_children
                    )
                )
            inline_children = []

            btype = child["type"]
            cstart, cend = child["start"], child["end"]
            if btype == "pre":
                blocks.append(
                    InputRichBlockPreformatted(
                        text=text[cstart:cend],
                        language=child.get("language") or None,
                    )
                )
            elif btype == "blockquote":
                q_blocks = _split_inline_run_into_paragraphs(
                    text, cstart, cend, child.get("children", [])
                )
                if q_blocks:
                    blocks.append(InputRichBlockBlockQuotation(blocks=q_blocks))
            elif btype == "expandable_blockquote":
                q_blocks = _split_inline_run_into_paragraphs(
                    text, cstart, cend, child.get("children", [])
                )
                if q_blocks:
                    blocks.append(
                        InputRichBlockExpandableBlockQuotation(blocks=q_blocks)
                    )
            run_start = cend
        else:
            inline_children.append(child)

    if run_start < len(text) or inline_children:
        blocks.extend(
            _split_inline_run_into_paragraphs(
                text, run_start, len(text), inline_children
            )
        )

    return blocks or [InputRichBlockParagraph(text=".")]


# ---------------------------------------------------------------------------
# Received RichMessage -> InputRichMessage conversion (for replying to rich msgs)
# ---------------------------------------------------------------------------


def _strip_buttons_from_rich_text(rt):
    """Recursively strip buttonurl patterns from a serialized RichText value."""
    if isinstance(rt, str):
        return BUTTON_PATTERN.sub("", rt)
    if isinstance(rt, list):
        cleaned = [_strip_buttons_from_rich_text(item) for item in rt]
        return _simplify_rich_text(cleaned)
    if isinstance(rt, dict):
        out = dict(rt)
        if "text" in out:
            out["text"] = _strip_buttons_from_rich_text(out["text"])
        return out
    return rt


def _convert_received_block(block: dict) -> dict | None:
    """Convert a received Telegram RichBlock dict into an InputRichBlock dict."""
    if not isinstance(block, dict):
        return None
    btype = block.get("type")

    if btype == "paragraph":
        text = _strip_buttons_from_rich_text(block.get("text", ""))
        if isinstance(text, str):
            text = text.strip()
        elif isinstance(text, list):
            while text and isinstance(text[0], str):
                trimmed = text[0].lstrip()
                if trimmed:
                    text[0] = trimmed
                    break
                text.pop(0)
            while text and isinstance(text[-1], str):
                trimmed = text[-1].rstrip()
                if trimmed:
                    text[-1] = trimmed
                    break
                text.pop()
            text = _simplify_rich_text(text)
        if text == "":
            return None
        return {"type": "paragraph", "text": text}

    if btype in ("heading", "pre", "footer", "pullquote"):
        out = dict(block)
        if "text" in out:
            cleaned = _strip_buttons_from_rich_text(out["text"])
            if isinstance(cleaned, str):
                cleaned = cleaned.strip()
            if cleaned == "":
                return None
            out["text"] = cleaned
        return out

    if btype in ("divider", "mathematical_expression", "anchor", "table", "buttons"):
        return dict(block)

    if btype in ("blockquote", "expandable_blockquote"):
        nested = [
            b for b in (_convert_received_block(c) for c in block.get("blocks", []))
            if b is not None
        ]
        if not nested:
            return None
        out = {"type": btype, "blocks": nested}
        if block.get("credit") is not None:
            out["credit"] = block["credit"]
        return out

    if btype == "details":
        nested = [
            b for b in (_convert_received_block(c) for c in block.get("blocks", []))
            if b is not None
        ]
        if not nested:
            return None
        out = {"type": "details", "summary": block.get("summary", ""), "blocks": nested}
        if block.get("is_open"):
            out["is_open"] = True
        return out

    if btype == "list":
        items = []
        for item in block.get("items", []):
            nested = [
                b for b in (_convert_received_block(c) for c in item.get("blocks", []))
                if b is not None
            ]
            if not nested:
                continue
            new_item = {"blocks": nested}
            for key in ("has_checkbox", "is_checked", "value", "type"):
                if key in item and item[key] is not None:
                    new_item[key] = item[key]
            items.append(new_item)
        return {"type": "list", "items": items} if items else None

    if btype in ("collage", "slideshow"):
        nested = [
            b for b in (_convert_received_block(c) for c in block.get("blocks", []))
            if b is not None
        ]
        if not nested:
            return None
        out = {"type": btype, "blocks": nested}
        if block.get("caption") is not None:
            out["caption"] = block["caption"]
        return out

    # Media blocks: reuse Telegram file_id via InputMedia*
    if btype == "photo" and block.get("photo"):
        largest = block["photo"][-1]
        media: dict = {"type": "photo", "media": largest["file_id"]}
        if block.get("has_spoiler"):
            media["has_spoiler"] = True
        out = {"type": "photo", "photo": media}
        if block.get("caption") is not None:
            out["caption"] = block["caption"]
        return out

    if btype in ("video", "animation", "document", "audio", "voice_note"):
        media_obj = block.get(btype)
        if isinstance(media_obj, dict) and "file_id" in media_obj:
            media = {"type": btype, "media": media_obj["file_id"]}
            if block.get("has_spoiler") and btype in ("video", "animation"):
                media["has_spoiler"] = True
            out = {"type": btype, btype: media}
            if block.get("caption") is not None:
                out["caption"] = block["caption"]
            return out

    return None


def _received_rich_to_input(rich_message: dict) -> InputRichMessage:
    """Convert a received `Message.rich_message` dict to an `InputRichMessage`."""
    blocks = [
        b
        for b in (
            _convert_received_block(blk) for blk in rich_message.get("blocks", [])
        )
        if b is not None
    ]
    if not blocks:
        blocks = [InputRichBlockParagraph(text=".")]
    return InputRichMessage(
        blocks=blocks,
        is_rtl=rich_message.get("is_rtl"),
    )


# ---------------------------------------------------------------------------
# Button parsing & raw text -> InputRichMessage
# ---------------------------------------------------------------------------


def _has_rich_markdown(text: str) -> bool:
    return any(pat.search(text) for pat in _RICH_MD_PATTERNS)


def _strip_button_patterns(text: str) -> str:
    """Remove [Text](buttonurl://URL) definitions and clean blank button lines."""
    cleaned, _ = _strip_spans_with_entities(text, [], BUTTON_PATTERN)
    return cleaned


def _parse_buttons(text: str) -> list[list[dict]]:
    """Parse [Text](buttonurl[#style]://URL[:same]) definitions into inline_keyboard rows."""
    buttons = []
    for match in BUTTON_PATTERN.finditer(text):
        raw_style = match.group(2)
        style = raw_style.lower() if raw_style else None
        buttons.append({
            "text": match.group(1),
            "url": match.group(3).strip(),
            "style": style if style in VALID_BUTTON_STYLES else None,
            "same_line": match.group(4) == ":same",
        })

    keyboard: list[list[dict]] = []
    current_row: list[dict] = []

    for btn in buttons:
        button_data: dict = {"text": btn["text"], "url": btn["url"]}
        if btn["style"]:
            button_data["style"] = btn["style"]

        if btn["same_line"]:
            current_row.append(button_data)
        else:
            if current_row:
                keyboard.append(current_row)
            current_row = [button_data]

    if current_row:
        keyboard.append(current_row)

    return keyboard


def _raw_text_to_rich_message(text: str) -> InputRichMessage:
    """Build an InputRichMessage from cleaned raw text (Rich Markdown or paragraphs)."""
    if not text:
        return InputRichMessage(blocks=[InputRichBlockParagraph(text=".")])
    if _has_rich_markdown(text):
        return InputRichMessage(markdown=text)
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]
    if not paragraphs:
        return InputRichMessage(blocks=[InputRichBlockParagraph(text=".")])
    return InputRichMessage(
        blocks=[InputRichBlockParagraph(text=p) for p in paragraphs]
    )


def _usage_message() -> InputRichMessage:
    return InputRichMessage(
        blocks=[
            InputRichBlockSectionHeading(text=RichTextBold("Button"), size=1),
            InputRichBlockParagraph(
                text=(
                    "Send text and button definitions after /button, or reply "
                    "to any message with /button."
                )
            ),
            InputRichBlockPreformatted(
                text=(
                    "/button **Hello**\n"
                    "[GitHub](buttonurl#primary://https://github.com)\n"
                    "[Docs](buttonurl#success://https://core.telegram.org:same)"
                )
            ),
        ]
    )


def _send_rich(chat_id, rich_message: InputRichMessage, bot_token: str, keyboard=None):
    reply_markup = {"inline_keyboard": keyboard} if keyboard else None
    payload = send_rich_payload(chat_id, rich_message, reply_markup=reply_markup)

    btn_count = sum(len(row) for row in keyboard) if keyboard else 0
    print(
        f"[button] sending rich message: chat={chat_id} buttons={btn_count}",
        flush=True,
    )

    result = _api("sendRichMessage", bot_token, payload)
    if result and result.get("ok"):
        print(
            f"[button] message sent: {result.get('result', {}).get('message_id')}",
            flush=True,
        )
        return True
    print("[button] send failed", flush=True)
    return False


def run(message, bot_token):
    """Handles /button — format message with inline buttons using Rich Message API."""
    chat_id = message["chat"]["id"]
    text = message.get("text", "")

    print(
        f"[button] run() — msg_id={message.get('message_id')} "
        f"has_reply={'reply_to_message' in message} "
        f"text={repr(text[:80])}",
        flush=True,
    )

    parts = text.split(maxsplit=1)
    cmd_args = parts[1] if len(parts) > 1 else ""

    if "reply_to_message" in message:
        reply = message["reply_to_message"]

        if "rich_message" in reply:
            plain = rich_message_to_plain(reply["rich_message"])
            keyboard = _parse_buttons(plain) or _parse_buttons(cmd_args)
            rich_msg = _received_rich_to_input(reply["rich_message"])
            _send_rich(chat_id, rich_msg, bot_token, keyboard=keyboard or None)
            return ""

        source = reply.get("text") or reply.get("caption") or ""
        entities = reply.get("entities") or reply.get("caption_entities") or []

        if not source:
            err_msg = InputRichMessage(
                blocks=[
                    InputRichBlockSectionHeading(text=RichTextBold("Button"), size=1),
                    InputRichBlockParagraph(
                        text="No text content in replied message."
                    ),
                ],
                skip_entity_detection=True,
            )
            _send_rich(chat_id, err_msg, bot_token)
            return ""

        keyboard = _parse_buttons(source) or _parse_buttons(cmd_args)
        py_entities = _entities_to_py_spans(source, entities)
        has_fmt = any(e.get("type") in _FORMATTING_ENTITY_TYPES for e in py_entities)

        if has_fmt:
            cleaned, adj_entities = _strip_spans_with_entities(
                source, py_entities, BUTTON_PATTERN
            )
            blocks = _entities_to_rich_blocks(cleaned, adj_entities)
            rich_msg = InputRichMessage(blocks=blocks)
        else:
            cleaned = _strip_button_patterns(source)
            rich_msg = _raw_text_to_rich_message(cleaned)

        _send_rich(chat_id, rich_msg, bot_token, keyboard=keyboard or None)
        return ""

    # Direct /button <content> mode
    keyboard = _parse_buttons(cmd_args)
    if not keyboard:
        _send_rich(chat_id, _usage_message(), bot_token)
        return ""

    # Determine where the command prefix ends in `text` so entities stay aligned.
    cmd_token = parts[0]
    prefix_cut = len(cmd_token)
    while prefix_cut < len(text) and text[prefix_cut].isspace():
        prefix_cut += 1

    msg_entities = message.get("entities") or []
    py_entities = _entities_to_py_spans(text, msg_entities)
    has_fmt = any(
        e.get("type") in _FORMATTING_ENTITY_TYPES and e["start"] >= prefix_cut
        for e in py_entities
    )

    if has_fmt:
        cleaned, adj_entities = _strip_spans_with_entities(
            text, py_entities, BUTTON_PATTERN, prefix_cut=prefix_cut
        )
        blocks = _entities_to_rich_blocks(cleaned, adj_entities)
        rich_msg = InputRichMessage(blocks=blocks)
    else:
        cleaned = _strip_button_patterns(cmd_args)
        rich_msg = _raw_text_to_rich_message(cleaned)

    _send_rich(chat_id, rich_msg, bot_token, keyboard=keyboard)
    return ""


def handle_callback(callback_query, bot_token):
    """Handles button clicks (URL buttons don't need callback handling)."""
    pass
