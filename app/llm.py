"""LLM providers behind one interface (Strategy pattern, SRS FR-7.1–7.4, D-11).

The lecturer picks a provider and a model in Settings and pastes an API key. The key is stored on the
server only and never sent back to the browser (it is shown masked). Without a key, `OfflineClient` is
used and the AI features fall back to offline methods.
"""
import os
import re
import sqlite3
import time
from abc import ABC, abstractmethod

# 2–3 well-known models per provider, cheapest/fastest first (SRS FR-7.1a, D-15).
# Model names change often: verified against the providers' docs on 2026-11-16; a custom ID is also allowed.
MODEL_CATALOG = {
    "google": {"label": "Google Gemini", "key_url": "https://aistudio.google.com/apikey", "models": [
        ("gemini-3.5-flash-lite", "Gemini 3.5 Flash-Lite — fast, cheapest"),
        ("gemini-3.8-flash", "Gemini 3.8 Flash — balanced"),
        ("gemini-4-carbon", "Gemini 4 Carbon — strongest"),
    ]},
    "anthropic": {"label": "Anthropic Claude", "key_url": "https://platform.claude.com/settings/keys", "models": [
        ("claude-haiku-5-5", "Claude Haiku 5.5 — fast, cheapest"),
        ("claude-sonnet-5-5", "Claude Sonnet 5.5 — balanced"),
        ("claude-opus-5-5", "Claude Opus 5.5 — strongest"),
    ]},
    "openai": {"label": "OpenAI", "key_url": "https://platform.openai.com/api-keys", "models": [
        ("gpt-6-luna", "GPT-6 Luna — fast, cheapest"),
        ("gpt-6.1-sol", "GPT-6.1 Sol — balanced"),
        ("gpt-6-astra", "GPT-6 Astra — strongest"),
    ]},
}
MAX_TOKENS = 16000


class LLMError(RuntimeError):
    pass


class LLMClient(ABC):
    """One method the rest of the app depends on. New providers are new subclasses (Open/Closed)."""

    def __init__(self, model: str = "", api_key: str = ""):
        self.model, self.api_key = model, api_key

    @property
    def name(self) -> str:
        return f"{MODEL_CATALOG[self.provider]['label']} · {self.model}"

    provider = ""
    can_transcribe = False

    @abstractmethod
    def complete(self, system: str, prompt: str) -> str: ...

    def transcribe(self, path: str, media_type: str) -> str:
        """An audio or video file → a WebVTT transcript. Only providers with `can_transcribe` support it."""
        raise LLMError("This provider can't transcribe recordings")


def _hebrew_share(text: str) -> float:
    """How much of the writing is Hebrew. `Names in code marks` don't count."""
    text = re.sub(r"`[^`]*`", "", text)
    hebrew, latin = len(re.findall("[א-ת]", text)), len(re.findall("[A-Za-z]", text))
    return hebrew / (hebrew + latin) if hebrew + latin else 1.0


def complete_in_hebrew(llm: LLMClient, system: str, prompt: str) -> str:
    """Feedback for our users is in Hebrew (D-18, D-39). When the material is in English a model sometimes drifts to
    English, so it is reminded at the end, and an answer that is still mostly English is sent back once to translate."""
    answer = llm.complete(system, prompt + "\n\n=== תזכורת ===\nכתוב את התשובה כולה בעברית, גם אם החומר באנגלית.")
    if _hebrew_share(answer) >= 0.5:
        return answer
    try:
        hebrew = llm.complete("Translate the text to Hebrew. Keep the Markdown, code, file names and technical terms. "
                              "Reply only with the translation, without adding or removing anything.", answer)
    except Exception:  # feedback in English is better than none
        return answer
    return hebrew if _hebrew_share(hebrew) > _hebrew_share(answer) else answer


class ClaudeClient(LLMClient):
    provider = "anthropic"

    def complete(self, system: str, prompt: str) -> str:
        import anthropic  # imported lazily: the app runs without the package
        client = anthropic.Anthropic(api_key=self.api_key)
        kwargs = {}
        if self.model in ("claude-opus-5-5", "claude-sonnet-5-5"):
            # If a safety classifier declines, retry on another model instead of failing.
            kwargs = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
        response = client.beta.messages.create(
            model=self.model, max_tokens=MAX_TOKENS, system=system,
            messages=[{"role": "user", "content": prompt}], **kwargs)
        if response.stop_reason == "refusal":
            raise LLMError("The model declined this request")
        return "".join(b.text for b in response.content if b.type == "text").strip()


TRANSCRIBE_PROMPT = """Transcribe this lecture recording word for word, in the language that is spoken. \
Do not translate, summarize or correct. Reply with a WebVTT file only: the first line is WEBVTT, then cues of \
one or two sentences with times written as 00:00:00.000 --> 00:00:00.000. If you can hear that a student is \
speaking and not the lecturer, start the cue's text with "Student: ". If there is no speech, reply with WEBVTT only."""


class GeminiClient(LLMClient):
    provider = "google"
    can_transcribe = True
    PROCESSING_LIMIT_S = 600  # Google prepares a video before the model can read it

    def transcribe(self, path: str, media_type: str) -> str:
        from google import genai
        client = genai.Client(api_key=self.api_key)
        media = client.files.upload(file=path, config={"mime_type": media_type})
        try:
            deadline = time.monotonic() + self.PROCESSING_LIMIT_S
            while media.state and media.state.name == "PROCESSING":
                if time.monotonic() > deadline:
                    raise LLMError("Google did not finish reading the recording. Try a shorter one")
                time.sleep(3)
                media = client.files.get(name=media.name)
            if media.state and media.state.name == "FAILED":
                raise LLMError("Google could not read this recording")
            response = client.models.generate_content(model=self.model, contents=[media, TRANSCRIBE_PROMPT])
            candidate = response.candidates[0] if response.candidates else None
            if candidate and candidate.finish_reason and candidate.finish_reason.name == "MAX_TOKENS":
                raise LLMError("The recording is too long to transcribe in one go. Split it into shorter parts")
            return (response.text or "").replace("```vtt", "").replace("```", "").strip()
        finally:
            client.files.delete(name=media.name)  # don't leave the class recording on Google's servers

    def complete(self, system: str, prompt: str) -> str:
        from google import genai
        client = genai.Client(api_key=self.api_key)
        if hasattr(client, "interactions"):  # current API (Interactions)
            return client.interactions.create(model=self.model, system_instruction=system,
                                              input=prompt).output_text.strip()
        from google.genai import types  # older SDK versions
        return client.models.generate_content(
            model=self.model, contents=prompt,
            config=types.GenerateContentConfig(system_instruction=system)).text.strip()


class OpenAIClient(LLMClient):
    provider = "openai"
    can_transcribe = True
    MAX_FILE_MB = 25  # OpenAI's limit for one file

    def transcribe(self, path: str, media_type: str) -> str:
        from openai import OpenAI
        if os.path.getsize(path) > self.MAX_FILE_MB * 1024 * 1024:
            raise LLMError(f"OpenAI accepts recordings up to {self.MAX_FILE_MB} MB. Use a shorter or audio-only file")
        with open(path, "rb") as f:  # whisper-1 is the model that returns timings as WebVTT
            return str(OpenAI(api_key=self.api_key).audio.transcriptions.create(
                model="whisper-1", file=f, response_format="vtt")).strip()

    def complete(self, system: str, prompt: str) -> str:
        from openai import OpenAI
        response = OpenAI(api_key=self.api_key).responses.create(model=self.model, instructions=system, input=prompt)
        return response.output_text.strip()


class OfflineClient(LLMClient):
    """No key configured. Features detect this and use offline methods instead."""
    provider = ""

    @property
    def name(self) -> str:
        return "Offline (no API key)"

    def complete(self, system: str, prompt: str) -> str:
        raise LLMError("No AI provider is configured")


CLIENTS = {c.provider: c for c in (ClaudeClient, GeminiClient, OpenAIClient)}


class LLMSettings:
    """One lecturer's provider, model and key, stored in the server's database (never in the browser)."""

    def __init__(self, db: sqlite3.Connection, lecturer_id: int):
        self.db, self.prefix = db, f"lecturer/{lecturer_id}/"

    def _get(self, key: str) -> str:
        r = self.db.execute("SELECT value FROM settings WHERE key = ?", (self.prefix + key,)).fetchone()
        return r["value"] if r else ""

    def _put(self, key: str, value: str) -> None:
        self.db.execute("INSERT INTO settings(key, value) VALUES (?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (self.prefix + key, value))

    def save(self, provider: str, model: str, api_key: str | None) -> None:
        """`api_key=None` keeps the stored key (the form never receives it back, only a mask)."""
        if provider not in CLIENTS:
            raise ValueError("Unknown provider")
        if not model.strip():
            raise ValueError("Choose a model")
        if provider != self._get("provider"):
            self._put("api_key", "")  # a key belongs to one provider
        self._put("provider", provider)
        self._put("model", model.strip())
        if api_key is not None and api_key.strip():
            self._put("api_key", api_key.strip())

    def clear_key(self) -> None:
        self._put("api_key", "")

    def public_view(self) -> dict:
        """What the settings screen may show. The key itself never leaves the server."""
        key = self._get("api_key")
        return {"provider": self._get("provider") or "google", "model": self._get("model"),
                "key_set": bool(key), "key_mask": f"{key[:3]}…{key[-4:]}" if len(key) > 8 else ("•••" if key else ""),
                "catalog": MODEL_CATALOG}

    def client(self) -> LLMClient:
        provider, model, key = self._get("provider"), self._get("model"), self._get("api_key")
        if provider in CLIENTS and model and key:
            return CLIENTS[provider](model, key)
        return OfflineClient()


def test_connection(client: LLMClient) -> str:
    """Tiny real request, so the lecturer knows the key and model work (FR-7.3)."""
    if isinstance(client, OfflineClient):
        raise LLMError("Add an API key first")
    return client.complete("Reply with exactly one word.", "Say OK.")
