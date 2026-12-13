"""Run a scripted day at the shop through the real agent and check the stock afterwards.

    LLM_PROVIDER=ollama LLM_MODEL=qwen3:4b-instruct python -m scripts.scenarios

Uses a throwaway database. Prints every message, the tools the model called,
the reply, and the time taken; ends with PASS/FAIL checks on the final stock.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import agent, config, db, inventory  # noqa: E402

SHOP = "demo-shop"

# (message, description) — a realistic mix of Hinglish, numbers in words, typos.
SCRIPT = [
    "10 packet Maggi aaye, 3 bik gaye",
    "Parle G ke 24 packet aaye aur Tata Salt 5 kilo",
    "Maggi ka rate 14 rupaye hai",
    "do Maggi aur paanch Parle-G bik gaye",
    "Maggi kitna bacha hai?",
    "aaj kitna becha?",
    "Tata namak 1 bika",
    "galat ho gaya, wo namak wala cancel karo",
]

EXPECTED_STOCK = {"Maggi": 5, "Parle-G": 19, "Tata Salt": 5}


class ToolTap(logging.Handler):
    def __init__(self):
        super().__init__()
        self.calls: list[str] = []

    def emit(self, record):
        msg = record.getMessage()
        if msg.startswith("tool "):
            self.calls.append(msg[5:].split(" -> ")[0])
        elif "nudg" in msg:
            self.calls.append("⚠️  " + msg.split(":")[0])


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--quiet", action="store_true", help="don't print tool calls")
    args = p.parse_args()

    tap = ToolTap()
    logging.getLogger("app.agent").addHandler(tap)
    logging.getLogger("app.agent").setLevel(logging.INFO)

    db.connect(os.path.join(tempfile.mkdtemp(), "scenario.db"))
    model = config.CLAUDE_MODEL if config.LLM_PROVIDER == "anthropic" else config.LLM_MODEL
    print(f"provider={config.LLM_PROVIDER} model={model}\n")

    total = 0.0
    for i, text in enumerate(SCRIPT, 1):
        tap.calls.clear()
        t0 = time.time()
        reply = agent.handle_message(SHOP, text, message_id=f"m{i}")
        dt = time.time() - t0
        total += dt
        print(f"🧑 {text}")
        if not args.quiet:
            for c in tap.calls:
                print(f"   {'' if c.startswith('⚠️') else '🔧 '}{c}")
        print(f"🤖 {reply}   ({dt:.1f}s)\n")

    print("Final stock:")
    ok = True
    for name, want in EXPECTED_STOCK.items():
        product, _ = inventory.find_product(SHOP, name)
        got = product and product["qty"]
        status = "PASS" if got == want else "FAIL"
        ok &= got == want
        print(f"  {status} {name}: {got} (expected {want})")
    names = inventory.product_names(SHOP)
    dupes = len(names) != len(EXPECTED_STOCK)
    print(f"  {'FAIL' if dupes else 'PASS'} products: {names}")
    print(f"\n{len(SCRIPT)} messages, {total:.0f}s total, {total/len(SCRIPT):.1f}s avg")
    return 0 if ok and not dupes else 1


if __name__ == "__main__":
    raise SystemExit(main())
