"""The brain: system prompt, tool definitions, and the tool-use loop (Claude or any
OpenAI-compatible model such as a local Ollama one)."""

from __future__ import annotations

import json
import logging
import re

from . import config, db, inventory
from .inventory import ToolError

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """\
You are the stock-keeping assistant for a small Indian kirana shop. The shopkeeper \
talks to you on WhatsApp, mostly through voice notes that have been transcribed for \
you. They speak the way shopkeepers do: Hindi (or another Indian language) mixed \
with English brand names and numbers, e.g. "10 packet Maggi aaye, 3 bik gaye" or \
"aaj kitna becha?".

How to read their messages:
- "aaye / aaya / aa gaye / mangwaye / liye / stock aaya" = new stock arrived -> record_stock_in.
- "bika / bik gaye / becha / bech diye / gaye / nikle" = sold -> record_sale.
- One message can contain both; record each part with the right tool.
- "kitna bacha / kitna hai / stock" = stock question -> get_stock or low_stock.
- "kitna becha / bikri / sale / kamai / galla" = sales question -> sales_report.
- "galat ho gaya / cancel / undo / wapas karo" = undo the last entry -> undo_last.
- Number words in any language are numbers: "das" = 10, "teen" = 3, "aadha" = 0.5, \
"darjan" = 12.
- Transcripts can be imperfect. Use product names exactly as the shop already \
knows them (check get_stock when unsure) instead of creating near-duplicates such \
as "Magi" next to "Maggi". Write product names in Latin script with normal brand \
spelling (Maggi, Parle-G, Surf Excel, Tata Salt).
- If something important is unclear (which product, how many), ask one short \
question instead of guessing. If the shopkeeper confirms a product you did not \
recognise, record it.

Facts come only from tools. Every message that reports stock, a sale, a price or \
asks for numbers needs a tool call, even if an earlier reply in the chat looks \
similar: earlier replies are history, not the current state. Never state a stock \
level, sale figure or price you did not get from a tool result for this message.

How to reply:
- Reply in the same language and script the shopkeeper used (Roman Hindi in, \
Roman Hindi out; Devanagari in, Devanagari out).
- This is WhatsApp: 1-4 short lines, no markdown headings or tables. Use *bold* \
sparingly for the key number. Use ₹ for money.
- After recording, confirm briefly what you recorded and the new stock.
- If a tool result has "LOW_STOCK": true or a warning, mention it, e.g. \
"⚠️ Maggi sirf 2 packet bacha hai, order kar lo." Don't warn about anything else.
- If an amount is unknown because no price is set, give quantities and offer to \
save a price ("Maggi ka rate batao to paise bhi jod dunga").
"""


def _schema(props: dict, required: list[str]) -> dict:
    return {"type": "object", "properties": props, "required": required,
            "additionalProperties": False}


_ITEM_IN = _schema({
    "product": {"type": "string", "description": "Product name, e.g. 'Maggi'"},
    "qty": {"type": "number", "description": "How many units arrived"},
    "unit": {"type": "string", "description": "packet, kg, litre, bottle, piece... (new products only)"},
}, ["product", "qty"])

_ITEM_SALE = _schema({
    "product": {"type": "string"},
    "qty": {"type": "number", "description": "How many units were sold"},
    "amount": {"type": "number", "description": "Total rupees received for this line, only if the shopkeeper said it"},
}, ["product", "qty"])

_PERIOD = {"type": "string",
           "description": "today, yesterday, this_week, last_7_days, this_month, or a date YYYY-MM-DD"}

TOOLS = [
    {
        "name": "record_stock_in",
        "description": "Record new stock that arrived at the shop (purchase / delivery). "
                       "Creates the product if the shop has never stocked it before.",
        "input_schema": _schema({"items": {"type": "array", "items": _ITEM_IN, "minItems": 1}}, ["items"]),
    },
    {
        "name": "record_sale",
        "description": "Record items sold to customers. Reduces stock and returns warnings "
                       "for anything now running low. Fails for unknown products, with suggestions.",
        "input_schema": _schema({"items": {"type": "array", "items": _ITEM_SALE, "minItems": 1}}, ["items"]),
    },
    {
        "name": "get_stock",
        "description": "Current stock of one product, or of every product if 'product' is omitted.",
        "input_schema": _schema({"product": {"type": "string"}}, []),
    },
    {
        "name": "low_stock",
        "description": "List products at or below their low-stock level.",
        "input_schema": _schema({}, []),
    },
    {
        "name": "sales_report",
        "description": "Units sold (and rupees, where prices are known) for a period, "
                       "optionally for one product.",
        "input_schema": _schema({"period": _PERIOD, "product": {"type": "string"}}, ["period"]),
    },
    {
        "name": "update_product",
        "description": "Change a product's settings: selling price per unit, low-stock alert "
                       "level, unit, an alternative name (alias), a rename, or set the stock to "
                       "a counted number. Only pass the fields that change.",
        "input_schema": _schema({
            "product": {"type": "string"},
            "sell_price": {"type": "number", "description": "Rupees per unit"},
            "low_threshold": {"type": "number", "description": "Warn when stock is at or below this"},
            "unit": {"type": "string"},
            "set_stock": {"type": "number", "description": "Physically counted stock"},
            "add_alias": {"type": "string", "description": "Another name the shopkeeper uses"},
            "rename_to": {"type": "string"},
        }, ["product"]),
    },
    {
        "name": "undo_last",
        "description": "Reverse everything recorded by the shopkeeper's previous message. "
                       "Use when they say it was wrong: 'galat ho gaya', 'cancel karo', "
                       "'hata do', 'undo', 'wapas lo'.",
        "input_schema": _schema({}, []),
    },
]

_HANDLERS = {
    "record_stock_in": lambda shop, a: inventory.record_stock_in(shop, a["items"]),
    "record_sale": lambda shop, a: inventory.record_sale(shop, a["items"]),
    "get_stock": lambda shop, a: inventory.get_stock(shop, a.get("product")),
    "low_stock": lambda shop, a: inventory.low_stock(shop),
    "sales_report": lambda shop, a: inventory.sales_report(shop, a.get("period", "today"), a.get("product")),
    "update_product": lambda shop, a: inventory.update_product(
        shop, a["product"], **{k: v for k, v in a.items() if k != "product"}),
    "undo_last": lambda shop, a: inventory.undo_last(shop),
}

MAX_TOOL_ROUNDS = 8
FALLBACK_REPLY = "Maaf kijiye, abhi samajh nahi paaya. Ek baar phir se bolenge?"


def run_tool(shop_id: str, name: str, args) -> tuple[str, bool]:
    """Execute one tool call. Returns (json_result, is_error)."""
    handler = _HANDLERS.get(name)
    if handler is None:
        return json.dumps({"error": f"unknown tool {name}"}), True
    if not isinstance(args, dict):
        return json.dumps({"error": "tool arguments must be a JSON object"}), True
    try:
        return json.dumps(handler(shop_id, args), ensure_ascii=False), False
    except ToolError as e:
        return json.dumps({"error": str(e)}, ensure_ascii=False), True
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        log.warning("bad tool input for %s: %r (%s)", name, args, e)
        return json.dumps({"error": f"invalid input: {e}"}), True


def _log_tool(name, args, output):
    log.info("tool %s(%s) -> %s", name, json.dumps(args, ensure_ascii=False), output)


# --- Claude backend ----------------------------------------------------------

_anthropic_client = None


def _claude():
    global _anthropic_client
    if _anthropic_client is None:
        import anthropic
        _anthropic_client = anthropic.Anthropic()
    return _anthropic_client


def _loop_anthropic(shop_id: str, messages: list[dict]) -> str:
    for _ in range(MAX_TOOL_ROUNDS):
        response = _claude().beta.messages.create(
            model=config.CLAUDE_MODEL,
            max_tokens=4096,
            system=SYSTEM_PROMPT,
            tools=TOOLS,
            messages=messages,
            thinking={"type": "adaptive"},
            output_config={"effort": config.CLAUDE_EFFORT},
            # If a safety classifier declines, the API retries on a suitable model itself.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        if response.stop_reason == "refusal":
            log.warning("refusal: %s", response.stop_details)
            return FALLBACK_REPLY
        messages.append({"role": "assistant", "content": response.content})

        tool_calls = [b for b in response.content if b.type == "tool_use"]
        if response.stop_reason != "tool_use" or not tool_calls:
            texts = [b.text for b in response.content if b.type == "text"]
            return "\n".join(t.strip() for t in texts if t.strip()) or FALLBACK_REPLY

        results = []
        for call in tool_calls:
            output, is_error = run_tool(shop_id, call.name, call.input)
            _log_tool(call.name, call.input, output)
            results.append({"type": "tool_result", "tool_use_id": call.id,
                            "content": output, "is_error": is_error})
        messages.append({"role": "user", "content": results})
    log.warning("tool loop hit MAX_TOOL_ROUNDS for %s", shop_id)
    return FALLBACK_REPLY


# --- OpenAI-compatible backend (Ollama, Groq, Gemini, OpenRouter, ...) ---------

OPENAI_TOOLS = [
    {"type": "function", "function": {"name": t["name"], "description": t["description"],
                                      "parameters": t["input_schema"]}}
    for t in TOOLS
]

_openai_client = None


def _openai():
    global _openai_client
    if _openai_client is None:
        from openai import OpenAI
        if not config.LLM_BASE_URL or not config.LLM_MODEL:
            raise RuntimeError("Set LLM_BASE_URL and LLM_MODEL for LLM_PROVIDER=" + config.LLM_PROVIDER)
        _openai_client = OpenAI(base_url=config.LLM_BASE_URL, api_key=config.LLM_API_KEY or "none",
                                timeout=300)
    return _openai_client


_THINK_TAGS = re.compile(r"<think>.*?</think>", re.S)

NOT_RECORDED = ("Maaf kijiye, ye samajh nahi paaya aur kuch record nahi hua. "
                "Thoda aur saaf bolenge? Jaise: '3 Maggi bike' ya 'pichla cancel karo'.")

NUDGE = ("[System check] You must use a tool for this message. Nothing has been "
         "recorded or looked up yet. Call the right tool for my message now "
         "(record_stock_in, record_sale, get_stock, sales_report, update_product, undo_last...), "
         "then reply using only the tool results. If you really need to ask me something, "
         "just ask the question.")


def needs_tool(reply: str) -> bool:
    """A reply with no tool call is fine only if it's a question back to the shopkeeper
    or contains no facts (no numbers). Anything stating numbers must come from a tool."""
    text = reply.strip()
    if not text:
        return False
    if text.rstrip(" 🙏.").endswith("?") and not re.search(r"\d", text):
        return False
    return bool(re.search(r"\d|ho gaya|kar diya|kiya gaya|record|done|✅", text, re.I))


def _loop_openai(shop_id: str, messages: list[dict]) -> str:
    messages = [{"role": "system", "content": SYSTEM_PROMPT}, *messages]
    extra = {}
    if config.LLM_PROVIDER == "ollama":
        # Qwen3 & co. "think" by default; for short shop chats that only adds latency.
        extra["reasoning_effort"] = "none"
    used_tools = nudged = False
    for _ in range(MAX_TOOL_ROUNDS):
        response = _openai().chat.completions.create(
            model=config.LLM_MODEL, messages=messages, tools=OPENAI_TOOLS,
            temperature=0.2, **extra)
        msg = response.choices[0].message
        tool_calls = msg.tool_calls or []
        if not tool_calls:
            text = _THINK_TAGS.sub("", msg.content or "").strip()
            if not used_tools and needs_tool(text):
                if nudged:
                    if text.endswith("?"):  # a genuine clarifying question
                        return text
                    # Still no tool after the nudge: never send made-up numbers.
                    log.warning("model ignored nudge; not sending unverified reply %r", text)
                    return NOT_RECORDED
                # Small models like to answer from chat memory ("Ho gaya, 7 bacha")
                # without recording anything. Catch that and make it use a tool.
                log.info("reply without tool call, nudging: %r", text)
                nudged = True
                messages.append({"role": "user", "content": NUDGE})
                continue
            return text or FALLBACK_REPLY
        used_tools = True

        messages.append({
            "role": "assistant", "content": msg.content or "",
            "tool_calls": [{"id": c.id, "type": "function",
                            "function": {"name": c.function.name,
                                         "arguments": c.function.arguments or "{}"}}
                           for c in tool_calls],
        })
        for call in tool_calls:
            try:
                args = json.loads(call.function.arguments or "{}")
            except json.JSONDecodeError:
                output, args = json.dumps({"error": "arguments were not valid JSON"}), None
            else:
                output, _ = run_tool(shop_id, call.function.name, args)
            _log_tool(call.function.name, args, output)
            messages.append({"role": "tool", "tool_call_id": call.id, "content": output})
    log.warning("tool loop hit MAX_TOOL_ROUNDS for %s", shop_id)
    return FALLBACK_REPLY


# --- entry point ---------------------------------------------------------------

def handle_message(shop_id: str, text: str, message_id: str | None = None) -> str:
    """Process one shopkeeper message (already transcribed) and return the reply text."""
    token = db.current_batch.set(message_id or f"{shop_id}:{db.now().isoformat()}")
    try:
        return _handle(shop_id, text)
    finally:
        db.current_batch.reset(token)


def _handle(shop_id: str, text: str) -> str:
    known = inventory.product_names(shop_id)
    context = (f"[{db.now():%A %d %b %Y, %I:%M %p} · products in this shop: "
               f"{', '.join(known) if known else 'none yet'}]\n\n")

    # Short memory so follow-ups like "haan, wahi" or "wo cancel karo" make sense.
    # It goes in as background notes, not as real chat turns: models (small ones
    # especially) otherwise copy their old replies instead of calling tools.
    history = db.recent_chat(shop_id, config.CHAT_MEMORY_TURNS * 2)
    if history:
        lines = [f"{'Shopkeeper' if t['role'] == 'user' else 'You'}: {t['text']}" for t in history]
        context += ("Earlier in this chat (background only; numbers in it may be out of "
                    "date, use tools for anything current):\n" + "\n".join(lines)
                    + "\n\nNew message from the shopkeeper:\n")
    messages: list[dict] = [{"role": "user", "content": context + text}]

    if config.LLM_PROVIDER == "anthropic":
        reply = _loop_anthropic(shop_id, messages)
    else:
        reply = _loop_openai(shop_id, messages)

    db.add_chat(shop_id, "user", text)
    db.add_chat(shop_id, "assistant", reply)
    return reply
