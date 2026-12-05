# -*- coding: utf-8 -*-
"""Opt-in Second Brain AI Compendium (Gemini or OpenAI-compatible, pure stdlib `urllib`).

Zero Qt dependencies and zero extra pip libraries. Strictly opt-in: makes NO network
calls unless explicitly triggered by the user with a configured API key / endpoint.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from vault_db import VaultDB

DEFAULT_GEMINI_MODEL = "gemini-2.5-flash"
DEFAULT_OPENAI_ENDPOINT = "http://localhost:11434/v1/chat/completions"


@dataclass
class AIConfig:
    enabled: bool = False
    provider: str = "gemini"   # "gemini" | "openai"
    api_key: str = ""
    model: str = DEFAULT_GEMINI_MODEL
    endpoint: str = DEFAULT_OPENAI_ENDPOINT

    def is_ready(self) -> bool:
        if not self.enabled:
            return False
        prov = (self.provider or "gemini").strip().lower()
        if prov == "gemini":
            return bool((self.api_key or "").strip())
        ep = (self.endpoint or "").strip()
        return ep.startswith("http://") or ep.startswith("https://")


@dataclass
class AIResponse:
    ok: bool
    text: str = ""
    citations: list[str] = field(default_factory=list)
    error: str = ""


def _post_json(url: str, payload: dict, headers: dict[str, str], timeout: int = 35) -> tuple[dict | None, str]:
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw), ""
    except urllib.error.HTTPError as exc:
        code = exc.code
        if code == 401 or code == 403:
            return None, f"Authentication failed (HTTP {code}). Check your AI API key in Settings."
        if code == 429:
            return None, "AI rate limit reached (HTTP 429). Please wait a moment and try again."
        return None, f"AI endpoint returned HTTP {code}."
    except urllib.error.URLError as exc:
        return None, f"Network error reaching AI endpoint: {exc.reason}"
    except (TimeoutError, ValueError, OSError) as exc:
        return None, f"AI request failed: {exc}"


def _call_llm(cfg: AIConfig, system_prompt: str, user_prompt: str) -> AIResponse:
    if not cfg.is_ready():
        return AIResponse(ok=False, error="AI Compendium is disabled or missing API key. Configure it in Settings.")

    prov = (cfg.provider or "gemini").strip().lower()
    if prov == "gemini":
        model = urllib.parse.quote((cfg.model or DEFAULT_GEMINI_MODEL).strip(), safe="-._")
        key = urllib.parse.quote(cfg.api_key.strip(), safe="")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={key}"
        payload = {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": {"temperature": 0.35, "maxOutputTokens": 1200},
        }
        data, err = _post_json(url, payload, {"Content-Type": "application/json"})
        if err or not data:
            return AIResponse(ok=False, error=err or "Empty response from Gemini.")
        try:
            parts = data["candidates"][0]["content"]["parts"]
            text = "\n".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
            return AIResponse(ok=bool(text), text=text, error="" if text else "Gemini returned empty text.")
        except (KeyError, IndexError, TypeError):
            return AIResponse(ok=False, error="Unexpected response format from Gemini.")

    # OpenAI-compatible (Ollama, LM Studio, OpenAI, etc.)
    headers = {"Content-Type": "application/json"}
    if cfg.api_key.strip():
        headers["Authorization"] = f"Bearer {cfg.api_key.strip()}"
    payload = {
        "model": (cfg.model or "llama3.2").strip(),
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.35,
    }
    data, err = _post_json(cfg.endpoint.strip(), payload, headers)
    if err or not data:
        return AIResponse(ok=False, error=err or "Empty response from AI endpoint.")
    try:
        text = str(data["choices"][0]["message"]["content"] or "").strip()
        return AIResponse(ok=bool(text), text=text, error="" if text else "Endpoint returned empty text.")
    except (KeyError, IndexError, TypeError):
        return AIResponse(ok=False, error="Unexpected OpenAI-compatible response format.")


def ask_vault(question: str, db: VaultDB, cfg: AIConfig, top_k: int = 6) -> AIResponse:
    """Answer a question grounded in the user's indexed Velvet Storage vault (RAG)."""
    q = (question or "").strip()
    if not q:
        return AIResponse(ok=False, error="Please enter a question.")

    hits = db.query_files(search=q, limit=top_k)
    if not hits:
        # Broaden using longest meaningful words if exact AND matched zero docs
        words = sorted({w for w in q.split() if len(w) >= 3}, key=len, reverse=True)
        for w in words[:3]:
            hits = db.query_files(search=w, limit=top_k)
            if hits:
                break

    citations: list[str] = []
    context_blocks: list[str] = []
    for item in hits[:top_k]:
        rp = item["rel_path"]
        citations.append(rp)
        excerpt = (item.get("summary") or item.get("extracted_text") or "")[:1800].strip()
        meta = f"[{rp}] (course={item.get('course') or 'General'}, tags={','.join(item.get('tags') or [])})"
        context_blocks.append(f"{meta}\n{excerpt or '(metadata only)'}")

    context_str = "\n\n---\n\n".join(context_blocks) if context_blocks else "(No matching documents found in vault.)"
    system_prompt = (
        "You are the Velvet Compendium, a concise and insightful Second Brain assistant inside Velvet Storage. "
        "Answer the user's question in the same language they used (Indonesian or English), strictly grounded "
        "in the provided vault excerpts when available. Always cite matching file paths in square brackets. "
        "If the vault excerpts do not contain the answer, say so clearly."
    )
    user_prompt = f"User Question:\n{q}\n\nRelevant Vault Documents:\n{context_str}"
    res = _call_llm(cfg, system_prompt, user_prompt)
    res.citations = citations
    return res


def distill_document(name: str, text: str, cfg: AIConfig, mode: str = "summary") -> AIResponse:
    """Distill a note/PDF/slide into structured Markdown summary or study quiz flashcards."""
    clean = (text or "").strip()
    if not clean:
        return AIResponse(ok=False, error="This file has no extractable text to distill.")
    excerpt = clean[:14_000]

    if mode == "quiz":
        system_prompt = (
            "You are a university study coach. Create 5 concise exam-ready Q&A flashcards in Markdown "
            "based strictly on the source text. Match the language of the document (Indonesian or English)."
        )
        user_prompt = f"Document: {name}\n\nCreate 5 flashcards (Question + clear Answer) from:\n\n{excerpt}"
    else:
        system_prompt = (
            "You are a Second Brain distiller following the Progressive Summarization method. "
            "Produce a crisp Markdown summary with: (1) One-line Core Takeaway, (2) 4-6 Key Concepts "
            "in bullet points, and (3) Actionable Study / Review Notes. Match the document's language."
        )
        user_prompt = f"Document: {name}\n\nDistill this material:\n\n{excerpt}"

    return _call_llm(cfg, system_prompt, user_prompt)
