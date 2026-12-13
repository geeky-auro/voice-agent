"""Record a real end-to-end run for the demo video.

Each voice note in demo/audio goes through the actual FastAPI webhook, local
Whisper, and the configured LLM. Only WhatsApp's servers are stubbed: "download
the voice note" reads the local file and "send a reply" is captured. The result
(transcripts, tool calls, replies, timings) is written to demo/run.json, which
scripts/make_demo.py turns into a video.

    python -m scripts.demo_run
"""

from __future__ import annotations

import json
import logging
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from fastapi.testclient import TestClient  # noqa: E402

from app import config, db, main, stt, whatsapp  # noqa: E402

SHOP = "919800000000"
NOTES = [f"note{i}.ogg" for i in range(1, 7)]


def main_() -> None:
    logging.basicConfig(level=logging.WARNING)
    config.WHATSAPP_APP_SECRET = None   # no Meta app here, so no signatures to check
    config.ALLOWED_NUMBERS = set()
    db.connect(os.path.join(tempfile.mkdtemp(), "demo.db"))

    tools: list[str] = []

    class Tap(logging.Handler):
        def emit(self, record):
            m = record.getMessage()
            if m.startswith("tool "):
                tools.append(m[5:].split(" -> ")[0])

    agent_log = logging.getLogger("app.agent")
    agent_log.setLevel(logging.INFO)
    agent_log.addHandler(Tap())

    sent: list[str] = []
    heard: list[str] = []
    whatsapp.mark_read = lambda _id: None
    whatsapp.send_text = lambda to, body, reply_to=None: sent.append(body)
    whatsapp.download_media = lambda media_id: (
        open(os.path.join(ROOT, "demo", "audio", media_id), "rb").read(), "audio/ogg; codecs=opus")
    real_transcribe = stt.transcribe

    def tap_transcribe(*a, **kw):
        text = real_transcribe(*a, **kw)
        heard.append(text)
        return text

    stt.transcribe = tap_transcribe

    client = TestClient(main.app)
    model = config.CLAUDE_MODEL if config.LLM_PROVIDER == "anthropic" else config.LLM_MODEL
    run = {"llm": f"{config.LLM_PROVIDER} · {model}",
           "stt": f"{config.STT_PROVIDER} · {config.WHISPER_MODEL}", "messages": []}

    for i, note in enumerate(NOTES, 1):
        tools.clear(), sent.clear(), heard.clear()
        payload = {"entry": [{"changes": [{"value": {"messages": [
            {"from": SHOP, "id": f"wamid.demo{i}", "type": "audio", "audio": {"id": note}}]}}]}]}
        t0 = time.time()
        r = client.post("/webhook", json=payload)   # background task runs before this returns
        dt = time.time() - t0
        assert r.status_code == 200, r.text
        reply = sent[0] if sent else ""
        if reply.startswith("🎙️"):              # split off the echoed transcript
            reply = reply.split("\n\n", 1)[1]
        entry = {"audio": f"audio/{note}", "heard": heard[0] if heard else "",
                 "tools": list(tools), "reply": reply, "seconds": round(dt, 1)}
        run["messages"].append(entry)
        print(json.dumps(entry, ensure_ascii=False, indent=1))

    with open(os.path.join(ROOT, "demo", "run.json"), "w") as f:
        json.dump(run, f, ensure_ascii=False, indent=2)
    print("wrote demo/run.json")


if __name__ == "__main__":
    main_()
