# 🏪 Dukaan Saathi: a WhatsApp voice agent for small shops

A shopkeeper sends a WhatsApp voice note in everyday Hinglish:

> 🎙️ *"10 packet Maggi aaye, 3 bik gaye"*

and the agent updates the stock and replies:

> Maggi: 10 aaye, 3 bike. Ab **7 packet** bacha hai. ✅

It warns when something runs low (*"⚠️ Maggi sirf 5 packet bacha hai, order kar lo"*),
answers questions like *"aaj kitna becha?"* or *"Parle-G kitna bacha hai?"*, remembers
prices and can undo a mistake (*"galat ho gaya, cancel karo"*).

**It runs completely free:** speech-to-text (Whisper) and the brain (an open model
through [Ollama](https://ollama.com)) both run on your own computer. No API keys and
no paid plans. Free cloud APIs (Groq, Gemini, OpenRouter) and Claude are optional
switches.

## Demo

<p align="center">
  <img src="demo/demo.gif" alt="Demo: Hinglish voice notes go in, the agent records stock and sales and replies" width="400">
</p>

▶️ **[Watch with sound (demo/demo.mp4)](demo/demo.mp4)**. You'll hear the voice notes.

> **What's real in this video:** every voice note went through the actual webhook
> code, local Whisper (`medium`) and `qwen3:4b-instruct` on Ollama, on a 4-core
> CPU with no GPU. The transcripts, tool calls and replies are exactly what it
> produced ([`demo/run.json`](demo/run.json)).
> **What's simulated:** the voices are synthetic (Piper's Hindi voice), the WhatsApp
> screen is a mock-up (WhatsApp's servers were stubbed), and the waiting is
> shortened. Each reply shows how long it really took.

---

## Contents

1. [What it does](#what-it-does)
2. [How it works](#how-it-works)
3. [Quick start: free, about 10 minutes](#quick-start-free-about-10-minutes)
4. [Choosing the brain and the ears](#choosing-the-brain-and-the-ears)
5. [Connect a real WhatsApp number](#connect-a-real-whatsapp-number)
6. [Testing](#testing)
7. [Known limitations](#known-limitations)
8. [Project layout](#project-layout)

---

## What it does

| The shopkeeper says (voice or text) | The agent |
|---|---|
| "10 packet Maggi aaye, 3 bik gaye" | records 10 in and 3 sold, replies with the new stock |
| "Parle G ke 24 packet aaye aur Tata Salt 5 kilo" | records both items; creates new products on the fly |
| "Maggi ka rate 14 rupaye hai" | saves the price, so sales get a rupee value |
| "do Maggi aur paanch Parle-G bik gaye" | records both sales (number words work), warns if stock is low |
| "Maggi kitna bacha hai?" | looks up current stock |
| "aaj kitna becha?" / "is hafte ki bikri?" | sales report: units and ₹ for today, yesterday, this week or this month |
| "galat ho gaya, cancel karo" | undoes everything the previous message recorded |
| "Maggi ko maggie bhi bolte hain" | adds an alias, so later notes match the same product |

Each voice reply starts by echoing what the agent heard, so the shopkeeper can spot a
mis-heard word straight away. Every phone number gets its own shop, so one server can
serve many shopkeepers.

## How it works

```
 WhatsApp voice note (OGG/Opus)
        │   Meta webhook → POST /webhook  (answered at once; work continues in background)
        ▼
 ┌──────────────┐   "10 packet Maggi aaye, 3 bik gaye"
 │ Speech→text  │   Whisper, run locally (free) · or Groq / Sarvam
 └──────┬───────┘   the shop's product names are passed as spelling hints
        ▼
 ┌──────────────┐   decides which tools to call:
 │  LLM brain   │   record_stock_in · record_sale · get_stock · low_stock
 │ (tool calls) │   sales_report · update_product · undo_last
 └──────┬───────┘   Ollama (local, free) · Groq / Gemini / OpenRouter (free tiers) · Claude
        ▼
 ┌──────────────┐   every change is a logged movement (in / sale / adjust),
 │   SQLite     │   so totals are exact and "undo" is reliable
 └──────┬───────┘
        ▼
 WhatsApp text reply, in the shopkeeper's own language and script
```

**Numbers never come from the model.** Stock levels, sales and totals are computed
in SQL. The model only works out what the shopkeeper meant and writes the reply.
Small local models sometimes "answer" from memory without recording anything, so
the agent checks every reply: if it states numbers without having used a tool, the
model is told to use one, and if it still doesn't, the shopkeeper gets an honest
"samajh nahi paaya, kuch record nahi hua" instead of a made-up confirmation.

## Quick start: free, about 10 minutes

You need Python 3.10+ and about 6 GB of free disk space for the models.
Any laptop with 8 GB RAM will do; a GPU makes it much faster.

**1. Install Ollama and download a model** (the free "brain")

```bash
# macOS / Windows: download from https://ollama.com/download
# Linux:
curl -fsSL https://ollama.com/install.sh | sh

ollama pull qwen3:4b-instruct      # 2.5 GB, good at tool calling
```

Got a strong machine (16 GB+ RAM or a GPU)? `qwen3:8b` or `qwen3:14b` are more reliable.

**2. Get the code and install it**

```bash
git clone https://github.com/geeky-auro/voice-agent.git
cd voice-agent
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # the defaults already use Ollama + local Whisper
```

**3. Chat with it by typing**

```bash
python cli.py
```

```
you> 10 packet Maggi aaye, 3 bik gaye
bot> 10 packet Maggi aaye, 3 bik gaye. Maggi ka stock ab 7 packet hai. ✅
you> aaj kitna becha?
```

Add `-v` to see every tool call the model makes.

**4. Send it a voice note**

```bash
python cli.py --audio demo/audio/note1.ogg      # or any .ogg/.mp3/.m4a/.wav you record
```

The first run downloads the Whisper model (~0.5 GB for `small`).

**5. (Optional) check a model before you trust it**

```bash
python -m scripts.scenarios
```

This plays a scripted shop day (8 messages) through the real model and checks the
final stock. Use it whenever you try a different model.

## Choosing the brain and the ears

Everything is set in `.env`.

### Brain (`LLM_PROVIDER`)

| Provider | Cost | Key | Notes |
|---|---|---|---|
| `ollama` *(default)* | free | none | runs on your machine; private; speed depends on your hardware |
| `groq` | free tier | [console.groq.com/keys](https://console.groq.com/keys), no card | very fast; daily request limits |
| `gemini` | free tier | [aistudio.google.com/apikey](https://aistudio.google.com/apikey) | generous free limits; free-tier data may be used to improve Google's models |
| `openrouter` | free `:free` models | [openrouter.ai/keys](https://openrouter.ai/keys) | `openrouter/free` routes to a free model; low daily cap |
| `openai_compat` | depends | depends | any OpenAI-compatible server (LM Studio, vLLM, llama.cpp…); set `LLM_BASE_URL` |
| `anthropic` | paid | `ANTHROPIC_API_KEY` | Claude; the most reliable at tool calling and Hinglish |

Example `.env` for Groq:

```env
LLM_PROVIDER=groq
LLM_API_KEY=gsk_your_key
# LLM_MODEL=openai/gpt-oss-120b   (default; any Groq model with tool calling works)
```

Free tiers change often. Check the provider's current limits, and don't send real
customer data through a free tier that trains on it.

### Ears (`STT_PROVIDER`)

| Provider | Cost | Notes |
|---|---|---|
| `whisper_local` *(default)* | free | runs on your machine. `WHISPER_MODEL=small` is fast; `medium` is noticeably more accurate |
| `groq` | free tier | Whisper large-v3 in the cloud, very fast; needs `GROQ_API_KEY` |
| `sarvam` | paid, free credits | [Sarvam AI](https://www.sarvam.ai/) `saaras:v4`, built for Indian languages and code-mixing |

## Connect a real WhatsApp number

The WhatsApp Cloud API is free to start: Meta gives you a test number, and
replies to messages users send you are free.

1. Go to [developers.facebook.com/apps](https://developers.facebook.com/apps), then
   **Create app → Business**, and add the **WhatsApp** product.
2. Under **WhatsApp → API Setup**, copy the **Phone number ID** and the access
   token into `.env` (`WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_TOKEN`). The temporary
   token lasts 24 hours; for anything longer, create a System User token.
3. Add the shopkeeper's phone as a test recipient, and put the number in
   `ALLOWED_NUMBERS` (e.g. `919812345678`).
4. Copy **App settings → Basic → App secret** into `WHATSAPP_APP_SECRET`, and
   pick any random string for `WHATSAPP_VERIFY_TOKEN`.
5. Start the server and give it a public HTTPS address:
   ```bash
   uvicorn app.main:app --port 8000
   ngrok http 8000                   # or: cloudflared tunnel --url http://localhost:8000
   ```
6. In **WhatsApp → Configuration**, set the callback URL to
   `https://<your-address>/webhook`, enter the same verify token, and subscribe to
   **messages**.
7. Send a voice note from the shopkeeper's phone. 🎉

The server answers Meta immediately and does the work in the background, ignores
Meta's duplicate retries, checks the webhook signature, and handles one shop's
messages in order.

## Testing

```bash
pytest                         # 29 offline tests, no models or keys needed
python -m scripts.scenarios    # a scripted day against the real model (see above)
```

The offline tests cover the inventory logic, both LLM back-ends (with fake servers,
including the "replied without a tool" guard), and the webhook end to end.

Results from `scripts/scenarios.py` on a 4-core cloud CPU with no GPU:

| Model (Ollama) | Final stock correct | Avg time / message |
|---|---|---|
| `qwen3:4b-instruct` | ✅ 3/3 products, no duplicates, every message went through a tool | ~25 s |
| `qwen2.5:3b` | ❌ skipped tools, lost sales | ~10 s |
| `qwen3:4b` (thinking) | ❌ timed out: it reasons at length before every answer | — |

On a laptop with a GPU, or with Groq, replies take a few seconds.

## Known limitations

- **Speed on CPU.** A 4B model on a plain CPU takes 15–40 s per message. That's
  fine for WhatsApp, which is asynchronous, but use a GPU, a free cloud tier or
  Claude if you want instant replies.
- **Small models make mistakes.** The guard stops made-up confirmations, but a 4B
  model can still misunderstand a complicated message. Bigger models do better.
- **Speech-to-text slips.** Whisper sometimes hears *bacha* (left) as *becha*
  (sold). You can see this in the demo: "Maggi kitna bacha hai?" was heard as
  "becha", so the agent answered with Maggi's sales instead of its stock. The
  echoed transcript at the top of each reply makes such slips visible to the
  shopkeeper. Sarvam (`STT_PROVIDER=sarvam`) is built for exactly this kind of
  speech and should do better.
- **Proactive messages** (e.g. a morning low-stock summary) need a WhatsApp message
  template approved by Meta. Not built yet.

## Project layout

| Path | What it does |
|---|---|
| `app/main.py` | FastAPI webhook: verification, signature check, dedupe, background processing |
| `app/whatsapp.py` | WhatsApp Cloud API: download voice notes, send replies, read receipts |
| `app/stt.py` | Speech-to-text: local Whisper, Groq or Sarvam |
| `app/agent.py` | System prompt, tool definitions, tool-calling loop for Ollama/OpenAI-compatible models and Claude |
| `app/inventory.py` | Stock logic: fuzzy product matching, low-stock warnings, reports, undo |
| `app/db.py` | SQLite schema, per-shop chat memory |
| `cli.py` | Talk to the agent from a terminal |
| `scripts/scenarios.py` | Scripted shop day against a real model, with pass/fail checks |
| `scripts/demo_run.py`, `scripts/make_demo.py` | Record a real run and render the demo video |
| `tests/` | Offline tests |

### Re-recording the demo

```bash
pip install -r requirements-demo.txt && playwright install chromium
# demo/audio/*.ogg were generated with Piper's Hindi voice (hi_IN-pratham-medium)
WHISPER_MODEL=medium python -m scripts.demo_run    # real run → demo/run.json
python -m scripts.make_demo                         # → demo/demo.mp4, demo/demo.gif
```
