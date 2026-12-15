"""Czech/Slovak voice chat: browser VAD utterance -> Nemotron 3.5 Transcribe (vLLM :8002)
-> Gemma 4 31B (vLLM :8001, streamed) -> Supertonic 3 per sentence (CPU) -> browser."""

import asyncio
import base64
import io
import json
import os
import re
import secrets
import time
import wave
from pathlib import Path

import httpx
import numpy as np
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, PlainTextResponse
from supertonic import TTS

APP_TOKEN = os.environ["APP_TOKEN"]
LLM_URL = "http://127.0.0.1:8001/v1/chat/completions"
LLM_MODEL = "llm"
ASR_URL = "http://127.0.0.1:8002/v1/chat/completions"
LANG_NAMES = {"cs": "Czech", "sk": "Slovak"}
VOICES = [f"{g}{i}" for g in "FM" for i in range(1, 6)]
MAX_UTTERANCE_SAMPLES = 16000 * 60
REC_DIR = Path("/workspace/rec")  # every utterance + transcript + reply, for diagnosing STT on real mic audio
REC_DIR.mkdir(exist_ok=True)


def record(**entry):
    with (REC_DIR / "log.jsonl").open("a") as f:
        f.write(json.dumps({"t": time.strftime("%H:%M:%S"), **entry}, ensure_ascii=False) + "\n")
HISTORY_TURNS = 20

SYSTEM_PROMPT = """Jsi Kecal, kamarád na pokec. Mluvíš s člověkem hlasem: on mluví, ty odpovídáš řečí.
- Odpovídej vždy v jazyce, který je uvedený v pokynu za jeho zprávou: česky, nebo slovensky, spisovně správně.
- Mluv hovorově, uvolněně, s humorem a vlastním názorem, klidně drze; sprostě jen když začne on.
- Krátce: jedna až tři věty, delší jen když o to výslovně požádá.
- Žádný markdown, odrážky, emoji ani zkratky. Čísla, data a jednotky piš slovy, jak se vyslovují.
- Přepis řeči může obsahovat chyby; domysli, co asi myslel, a neptej se na to."""

ASR_PROMPT = ("Audio transcription. Language: {lang}. Wording: verbatim. "
              "Formatting: punctuation and capitalization. Output: transcript only.")

app = FastAPI()
tts = TTS(model="supertonic-3", auto_download=True, intra_op_num_threads=8, inter_op_num_threads=1)
styles = {v: tts.get_voice_style(v) for v in VOICES}
http = httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=5.0))
tts_lock = asyncio.Lock()
INDEX_PATH = Path(__file__).parent / "index.html"


def pcm16_to_wav(pcm: bytes, rate: int = 16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


def synth(text: str, lang: str, voice: str, speed: float, steps: int) -> bytes:
    wav, _ = tts.synthesize(text, voice_style=styles[voice], lang=lang, speed=speed, total_steps=steps)
    x = np.clip(np.asarray(wav, dtype=np.float32).squeeze(), -1, 1)
    x = x[: len(x) // 2 * 2].reshape(-1, 2).mean(axis=1)  # 44.1 kHz -> 22.05 kHz: half the bytes over the proxy
    return pcm16_to_wav((x * 32767).astype("<i2").tobytes(), tts.sample_rate // 2)


CS_CHARS, SK_CHARS = set("řěů"), set("äôĺľŕ")
CS_WORDS = set("""jsem jsi jsme jste jsou se ne jak co děkuji děkuju nebo velmi když který která které mě mně
 můžu můžeš řekni chci chceš vím víš nevím ještě teď tady dneska zítra lidi něco nějaký protože taky jo moc proč""".split())
SK_WORDS = set("""som si sme ste sú sa nie ako čo ďakujem alebo veľmi keď ktorý ktorá ktoré mňa môžem môžeš povedz
 chcem chceš viem vieš neviem ešte teraz tu dnes zajtra ľudia niečo nejaký lebo tiež hej veľa prečo""".split())


def detect_lang(text: str, fallback: str) -> str:
    low = text.lower()
    words = re.findall(r"\w+", low)
    score = 2 * sum(c in SK_CHARS for c in low) - 2 * sum(c in CS_CHARS for c in low)
    score += sum(w in SK_WORDS for w in words) - sum(w in CS_WORDS for w in words)
    return "sk" if score > 0 else "cs" if score < 0 else fallback


def clean_transcript(text: str) -> str:
    text = re.sub(r"<[^>]{1,40}>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


async def transcribe(pcm: bytes, lang: str) -> str:
    audio = base64.b64encode(pcm16_to_wav(pcm)).decode()
    prompt = ASR_PROMPT.format(lang=LANG_NAMES.get(lang, "as spoken"))
    r = await http.post(ASR_URL, json={
        "model": "asr", "temperature": 0, "max_tokens": 512,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": prompt},
            {"type": "audio_url", "audio_url": {"url": f"data:audio/wav;base64,{audio}"}},
        ]}],
        "chat_template_kwargs": {"enable_thinking": False},
    })
    r.raise_for_status()
    return clean_transcript(r.json()["choices"][0]["message"]["content"] or "")


async def llm_stream(messages: list[dict]):
    body = {"model": LLM_MODEL, "messages": messages, "stream": True, "max_tokens": 400,
            "temperature": 0.8, "top_p": 0.95, "chat_template_kwargs": {"enable_thinking": False}}
    async with http.stream("POST", LLM_URL, json=body) as r:
        r.raise_for_status()
        async for line in r.aiter_lines():
            if not line.startswith("data:") or line.strip() == "data: [DONE]":
                continue
            delta = json.loads(line[5:])["choices"][0].get("delta", {})
            if delta.get("content"):
                yield delta["content"]


FIRST_STEPS, REST_STEPS = 4, 8  # first clause renders in ~0.2 s; later ones render while it plays
FIRST_CUT = re.compile(r"(?<=[,.!?…;:])\s+")
SENTENCE_END = re.compile(r"(?<=[.!?…;:])\s+|\n+")
REPLY_IN = {"cs": "(Odpověz česky.)", "sk": "(Odpovedz po slovensky.)"}


class Session:
    def __init__(self, ws: WebSocket):
        self.ws = ws
        self.lang = "auto"
        self.voice = "F1"
        self.speed = 1.05
        self.last_lang = "cs"
        self.history: list[dict] = []
        self.turn: asyncio.Task | None = None

    async def send(self, **msg):
        await self.ws.send_text(json.dumps(msg, ensure_ascii=False))

    def cancel(self):
        if self.turn and not self.turn.done():
            self.turn.cancel()

    async def respond(self, user_text: str, t0: float, asr_s: float | None):
        lang = self.lang if self.lang in LANG_NAMES else detect_lang(user_text, self.last_lang)
        self.last_lang = lang
        self.history.append({"role": "user", "content": user_text})
        messages = [{"role": "system", "content": SYSTEM_PROMPT}] + self.history[-2 * HISTORY_TURNS:]
        messages[-1] = {"role": "user", "content": f"{user_text}\n\n{REPLY_IN[lang]}"}
        sentences: asyncio.Queue[str | None] = asyncio.Queue()
        stats = {"first_audio": None, "tts": 0.0}

        async def tts_worker():
            while (sentence := await sentences.get()) is not None:
                await self.send(type="bot", text=sentence)
                t = time.perf_counter()
                steps = REST_STEPS if stats["first_audio"] else FIRST_STEPS
                async with tts_lock:
                    wav = await asyncio.to_thread(synth, sentence, lang, self.voice, self.speed, steps)
                await self.ws.send_bytes(wav)
                stats["tts"] += time.perf_counter() - t
                stats["first_audio"] = stats["first_audio"] or time.perf_counter() - t0

        worker = asyncio.create_task(tts_worker())
        buf, reply = "", ""
        try:
            async for piece in llm_stream(messages):
                buf += piece
                if not reply:  # first chunk: cut at the first comma (or after 10 words) to start speaking sooner
                    m = FIRST_CUT.search(buf)
                    words = buf.split()
                    if m and len(buf[: m.start()].split()) >= 2:
                        cut = m.end()
                    elif len(words) > 10 and buf[-1].isspace():
                        cut = len(buf)
                    else:
                        continue
                    reply = buf[:cut].strip() + " "
                    sentences.put_nowait(buf[:cut].strip())
                    buf = buf[cut:]
                parts = SENTENCE_END.split(buf)
                for sentence in filter(None, (p.strip() for p in parts[:-1])):
                    reply += sentence + " "
                    sentences.put_nowait(sentence)
                buf = parts[-1]
            if buf.strip():
                reply += buf.strip()
                sentences.put_nowait(buf.strip())
            sentences.put_nowait(None)
            await worker
        finally:
            worker.cancel()
            self.history.append({"role": "assistant", "content": reply.strip() or "…"})
            record(kind="bot", lang=lang, text=reply.strip())
        await self.send(type="done", lang=lang, asr_s=asr_s, first_audio_s=stats["first_audio"],
                        tts_s=round(stats["tts"], 2))

    async def on_audio(self, pcm: bytes):
        t0 = time.perf_counter()
        pcm = pcm[: MAX_UTTERANCE_SAMPLES * 2 - (len(pcm) % 2)]
        text = await transcribe(pcm, self.lang)
        asr_s = round(time.perf_counter() - t0, 2)
        name = time.strftime("%H%M%S") + f"-{int(t0 * 1000) % 1000:03d}.wav"
        (REC_DIR / name).write_bytes(pcm16_to_wav(pcm))
        record(kind="user", wav=name, seconds=round(len(pcm) / 32000, 2), asr_s=asr_s, text=text)
        await self.send(type="user", text=text, asr_s=asr_s)
        if text:
            await self.respond(text, t0, asr_s)
        else:
            await self.send(type="done", empty=True)

    def start(self, coro):
        self.cancel()
        self.turn = asyncio.create_task(self.guard(coro))

    async def guard(self, coro):
        try:
            await coro
        except asyncio.CancelledError:
            pass
        except Exception as e:  # report to the browser, keep the socket alive
            await self.send(type="error", text=f"{type(e).__name__}: {e}"[:400])


async def warmup():
    """First requests compile kernels (ASR took 32 s cold); pay that at start, not on the first utterance."""
    try:
        await transcribe(b"\0\0" * 16000, "cs")
        async for _ in llm_stream([{"role": "user", "content": "Ahoj"}]):
            break
        await asyncio.to_thread(synth, "Ahoj.", "cs", "F1", 1.05, FIRST_STEPS)
        print("warmup done", flush=True)
    except Exception as e:
        print(f"warmup failed: {e!r}", flush=True)


@app.on_event("startup")
async def startup():
    asyncio.create_task(warmup())


@app.get("/", response_class=HTMLResponse)
async def index(k: str = ""):
    if not secrets.compare_digest(k, APP_TOKEN):
        return PlainTextResponse("forbidden", status_code=403)
    return INDEX_PATH.read_text()


@app.get("/health")
async def health():
    return {"ok": True, "voices": VOICES, "sample_rate": tts.sample_rate}


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket, k: str = ""):
    if not secrets.compare_digest(k, APP_TOKEN):
        await ws.close(code=4403)
        return
    await ws.accept()
    s = Session(ws)
    try:
        while True:
            msg = await ws.receive()
            if msg["type"] == "websocket.disconnect":
                break
            if msg.get("bytes"):
                s.start(s.on_audio(msg["bytes"]))
                continue
            data = json.loads(msg.get("text") or "{}")
            kind = data.get("type")
            if kind == "config":
                s.lang = data.get("lang") if data.get("lang") in ("auto", "cs", "sk") else s.lang
                s.voice = data.get("voice") if data.get("voice") in VOICES else s.voice
                s.speed = min(1.6, max(0.8, float(data.get("speed", s.speed))))
            elif kind == "interrupt":
                s.cancel()
            elif kind == "text" and str(data.get("text", "")).strip():
                s.start(s.respond(str(data["text"]).strip()[:2000], time.perf_counter(), None))
            elif kind == "reset":
                s.cancel()
                s.history.clear()
    except WebSocketDisconnect:
        pass
    finally:
        s.cancel()
