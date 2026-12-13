"""Turn demo/run.json (a real recorded run) into demo/demo.mp4 (with the voice notes'
audio) and demo/demo.gif (silent, plays inline on GitHub).

    python -m scripts.demo_run     # record the run first
    python -m scripts.make_demo

Needs: playwright (Chromium) and ffmpeg.
"""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = os.path.join(ROOT, "demo")
W, H = 540, 960

PAGE = """<!doctype html><html><head><meta charset="utf-8"><style>
:root { --bg:#ece5dd; --me:#d9fdd3; --bot:#ffffff; --bar:#1f6f5c; --ink:#111b21; --mute:#667781; }
* { box-sizing:border-box; margin:0; padding:0; }
body { width:%(W)dpx; height:%(H)dpx; font:16.5px/1.38 -apple-system, "Segoe UI", Roboto, "Noto Sans", "Noto Sans Devanagari", sans-serif;
       background:var(--bg); color:var(--ink); display:flex; flex-direction:column; overflow:hidden; }
header { background:var(--bar); color:#fff; padding:14px 16px 10px; }
header .t { font-weight:600; font-size:17px; display:flex; align-items:center; gap:10px; }
header .av { width:34px; height:34px; border-radius:50%%; background:#fff3; display:grid; place-items:center; font-size:18px; }
header .s { font-size:12.5px; opacity:.85; margin-top:6px; }
#chat { flex:1; overflow:hidden; padding:12px 12px 16px; display:flex; flex-direction:column; justify-content:flex-end; gap:8px; }
.row { display:flex; } .row.me { justify-content:flex-end; }
.b { max-width:82%%; padding:7px 10px 6px; border-radius:10px; box-shadow:0 1px .5px #0002; white-space:pre-wrap; }
.me .b { background:var(--me); border-top-right-radius:2px; } .bot .b { background:var(--bot); border-top-left-radius:2px; }
.voice { display:flex; align-items:center; gap:8px; min-width:220px; }
.play { width:28px; height:28px; border-radius:50%%; background:var(--bar); color:#fff; display:grid; place-items:center; font-size:12px; }
.wave { display:flex; align-items:center; gap:2px; height:24px; flex:1; }
.wave i { width:3px; border-radius:2px; background:#8696a0; display:block; }
.wave.on i { background:var(--bar); }
.dur { font-size:12px; color:var(--mute); }
.heard { font-size:13.5px; color:var(--mute); font-style:italic; margin-top:4px; }
.tools { display:flex; flex-wrap:wrap; gap:4px; margin-top:6px; }
.tools span { font:12px ui-monospace, Menlo, monospace; background:#eef3f1; color:#1f6f5c; border-radius:4px; padding:1px 5px; }
.meta { font-size:12px; color:var(--mute); text-align:right; margin-top:2px; }
.typing { font-style:italic; color:var(--mute); }
.card { position:absolute; inset:0; background:var(--bar); color:#fff; display:flex; flex-direction:column; justify-content:center; padding:40px; gap:14px; }
.card h1 { font-size:30px; line-height:1.15; } .card p { font-size:16px; opacity:.92; } .card li { margin:6px 0 0 18px; font-size:15px; }
.card .small { font-size:12.5px; opacity:.75; }
</style></head><body><header><div class="t"><div class="av">🏪</div>Dukaan Saathi <span style="font-weight:400;opacity:.8">· stock bot</span></div>
<div class="s">%(sub)s</div></header><div id="chat"></div>
<script>
function wave(seed, on){ let h=''; for(let i=0;i<34;i++){ const v=Math.abs(Math.sin(seed*13.7+i*1.9))*0.75+0.25; h+=`<i style="height:${Math.round(v*22)}px"></i>`;} return `<div class="wave ${on?'on':''}">${h}</div>`; }
window.render = (items) => {
  document.getElementById('chat').innerHTML = items.map(it => {
    if (it.kind==='voice') return `<div class="row me"><div class="b"><div class="voice"><div class="play">${it.playing?'❚❚':'▶'}</div>${wave(it.seed, it.playing)}<span class="dur">${it.dur}</span></div>${it.heard?`<div class="heard">🎙️ heard: “${it.heard}”</div>`:''}</div></div>`;
    if (it.kind==='typing') return `<div class="row bot"><div class="b typing">${it.text}</div></div>`;
    return `<div class="row bot"><div class="b">${it.html}${it.tools.length?`<div class="tools">${it.tools.map(t=>`<span>${t}</span>`).join('')}</div>`:''}<div class="meta">${it.meta}</div></div></div>`;
  }).join('');
};
window.card = (inner) => { const c=document.createElement('div'); c.className='card'; c.innerHTML=inner; document.body.appendChild(c); };
</script></body></html>"""


def wa_format(text: str) -> str:
    """WhatsApp markup (*bold*, _italic_) to HTML."""
    t = html.escape(text.strip())
    t = re.sub(r"\*\*?([^*\n]+?)\*\*?", r"<b>\1</b>", t)
    t = re.sub(r"(?<!\w)_([^_\n]+?)_(?!\w)", r"<i>\1</i>", t)
    return t


def short_tool(call: str) -> str:
    name, _, args = call.partition("(")
    try:
        data = json.loads(args[:-1] or "{}")
    except json.JSONDecodeError:
        return name
    items = data.get("items")
    if items:
        return f"{name}: " + ", ".join(f"{i.get('product')} ×{i.get('qty'):g}" for i in items)
    detail = ", ".join(f"{k}={v}" for k, v in data.items())
    return f"{name}({detail})" if detail else name


def audio_seconds(path: str) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=nw=1:nk=1", path], capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


def main() -> None:
    from playwright.sync_api import sync_playwright

    run = json.load(open(os.path.join(DEMO, "run.json")))
    msgs = run["messages"]
    sub = html.escape(f"Real run · {run['stt'].split(' · ')[-1].title()} Whisper + {run['llm'].split(' · ')[-1]}, "
                      "both on this machine")
    tmp = tempfile.mkdtemp()
    frames: list[tuple[str, float]] = []   # (png, seconds on screen)
    audio_at: list[tuple[str, float]] = []  # (file, start second)
    clock = 0.0

    with sync_playwright() as p:
        # PW_CHROMIUM lets you point at an existing Chromium instead of `playwright install`.
        exe = os.environ.get("PW_CHROMIUM")
        browser = p.chromium.launch(executable_path=exe) if exe else p.chromium.launch()
        page = browser.new_page(viewport={"width": W, "height": H}, device_scale_factor=1)
        page.set_content(PAGE % {"W": W, "H": H, "sub": sub})

        def shot(seconds: float):
            nonlocal clock
            path = os.path.join(tmp, f"f{len(frames):03d}.png")
            page.screenshot(path=path)
            frames.append((path, seconds))
            clock += seconds

        total_real = sum(m["seconds"] for m in msgs)
        page.evaluate("card", f"""<h1>🎙️ Voice notes in,<br>stock updated.</h1>
            <p>A shopkeeper speaks Hinglish on WhatsApp. The agent transcribes it, updates the stock,
            warns when something runs low and answers questions.</p>
            <ul><li>Speech-to-text: {html.escape(run['stt'])} — on this machine</li>
            <li>Brain: {html.escape(run['llm'])} — on this machine, free</li>
            <li>No API keys, no paid plans</li></ul>
            <p class="small">Real run, recorded {len(msgs)} voice notes · model replies took {total_real:.0f}s in total
            on a 4-core CPU (waits are shortened in this video). Voice notes are synthetic (Piper TTS);
            the WhatsApp screen is a simulation.</p>""")
        shot(5.0)
        page.evaluate("document.querySelector('.card').remove()")

        items: list[dict] = []
        for n, m in enumerate(msgs):
            audio = os.path.join(DEMO, m["audio"])
            dur = audio_seconds(audio)
            mmss = f"0:{round(dur):02d}"
            voice = {"kind": "voice", "seed": n + 1, "dur": mmss, "playing": True, "heard": ""}
            items.append(voice)
            page.evaluate("render", items)
            audio_at.append((audio, clock + 0.3))
            shot(dur + 0.6)

            voice["playing"] = False
            voice["heard"] = html.escape(m["heard"])
            items.append({"kind": "typing", "text": f"typing…  (took {m['seconds']:.0f}s on CPU, sped up)"})
            page.evaluate("render", items)
            shot(1.6)

            items.pop()
            items.append({"kind": "reply", "html": wa_format(m["reply"]),
                          "tools": [html.escape(short_tool(t)) for t in m["tools"]],
                          "meta": f"{m['seconds']:.0f}s · {len(m['tools'])} tool call{'s' if len(m['tools']) != 1 else ''}"})
            page.evaluate("render", items[-6:])
            shot(4.2 + min(len(m["reply"]) / 60, 3))
            items = items[-6:]

        page.evaluate("card", """<h1>Try it yourself</h1>
            <p>Free, local, open source.</p>
            <ul><li>ollama pull qwen3:4b-instruct</li><li>pip install -r requirements.txt</li>
            <li>python cli.py</li></ul>
            <p class="small">github.com/geeky-auro/voice-agent</p>""")
        shot(4.0)
        browser.close()

    # Video track: each frame held for its duration (concat demuxer).
    concat = os.path.join(tmp, "frames.txt")
    with open(concat, "w") as f:
        for path, sec in frames:
            f.write(f"file '{path}'\nduration {sec:.2f}\n")
        f.write(f"file '{frames[-1][0]}'\n")

    # Audio track: every voice note placed at the moment its bubble appears.
    inputs, filters = [], []
    for i, (path, start) in enumerate(audio_at):
        inputs += ["-i", path]
        ms = int(start * 1000)
        filters.append(f"[{i + 1}:a]aresample=48000,adelay={ms}|{ms}[a{i}]")
    mix = "".join(f"[a{i}]" for i in range(len(audio_at)))
    filters.append(f"{mix}amix=inputs={len(audio_at)}:normalize=0,apad[aout]")

    mp4 = os.path.join(DEMO, "demo.mp4")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", concat,
                    *inputs, "-filter_complex", ";".join(filters), "-map", "0:v", "-map", "[aout]",
                    "-vf", "fps=25,format=yuv420p", "-c:v", "libx264", "-crf", "26", "-preset", "slow",
                    "-c:a", "aac", "-b:a", "64k", "-shortest", "-movflags", "+faststart", mp4], check=True)

    gif = os.path.join(DEMO, "demo.gif")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", concat,
                    "-vf", "fps=4,split[a][b];[a]palettegen=max_colors=96[p];"
                           "[b][p]paletteuse=dither=bayer:bayer_scale=4", gif], check=True)
    shutil.copy(frames[min(len(frames) - 2, 9)][0], os.path.join(DEMO, "screenshot.png"))
    for f in (mp4, gif):
        print(f"wrote {os.path.relpath(f, ROOT)} ({os.path.getsize(f) / 1e6:.1f} MB)")
    print(f"length {clock:.0f}s")


if __name__ == "__main__":
    sys.exit(main())
