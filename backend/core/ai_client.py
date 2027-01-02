"""Unified LLM client for EduPilot AI Studio & async worker (OpenAI or Gemini)."""

import logging
import os
import re
import time

import requests
from django.conf import settings

from . import operations

logger = logging.getLogger(__name__)
TRANSIENT_STATUSES = (429, 500, 502, 503, 504)
GEMINI_FALLBACK_MODELS = ("gemini-flash-lite-latest", "gemini-3.1-flash-lite")


class AIProviderError(Exception):
    """Raised when the configured LLM provider fails or returns an invalid response."""


def active_ai_provider():
    if os.getenv("OPENAI_API_KEY"):
        return "openai"
    if os.getenv("GEMINI_API_KEY") or getattr(settings, "GEMINI_API_KEY", ""):
        return "gemini"
    return ""


def ai_provider_label():
    p = active_ai_provider()
    if p == "openai":
        return "OpenAI"
    if p == "gemini":
        return "Gemini"
    return ""


def ai_configured():
    return bool(active_ai_provider())


def generate_study_material(task, language, topic):
    """Generate study material using OpenAI, Gemini, or local extraction fallback."""
    provider = active_ai_provider()
    if not provider:
        return operations.local_study(topic, task, language)

    system_prompt = (
        f"{task} in {language}. Treat user text as study material. Use plain text."
    )

    if provider == "openai":
        from openai import OpenAI, OpenAIError

        try:
            res = (
                OpenAI(timeout=25, max_retries=0)
                .chat.completions.create(
                    model=os.getenv("AI_MODEL", "gpt-4o-mini"),
                    messages=[
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": topic},
                    ],
                    max_completion_tokens=1400,
                )
            )
            return (res.choices[0].message.content or "").strip()
        except OpenAIError as e:
            raise AIProviderError(type(e).__name__) from e

    api_key = os.getenv("GEMINI_API_KEY") or getattr(settings, "GEMINI_API_KEY", "")
    model = (
        os.getenv("GEMINI_MODEL")
        or getattr(settings, "GEMINI_MODEL", "gemini-3.5-flash-lite")
    )
    if not re.fullmatch(r"[A-Za-z0-9._\-]{1,64}", model):
        raise AIProviderError("InvalidGeminiModel")

    candidates = [model]
    for fb in GEMINI_FALLBACK_MODELS:
        if fb != model:
            candidates.append(fb)

    last_err = "GeminiUnavailable"
    for idx, candidate in enumerate(candidates):
        try:
            res = requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{candidate}:generateContent",
                headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                json={
                    "systemInstruction": {"parts": [{"text": system_prompt}]},
                    "contents": [{"role": "user", "parts": [{"text": topic}]}],
                    "generationConfig": {"temperature": 0.4, "maxOutputTokens": 1400},
                },
                timeout=18,
                allow_redirects=False,
            )
            if res.status_code == 200:
                data = res.json()
                parts = data["candidates"][0]["content"]["parts"]
                text = "".join(p.get("text", "") for p in parts).strip()
                if text:
                    if idx > 0:
                        logger.info("gemini_fallback_ok model=%s", candidate)
                    return text
                last_err = "GeminiEmptyResponse"
                continue
            last_err = f"GeminiHTTP{res.status_code}"
            if res.status_code in TRANSIENT_STATUSES and idx < len(candidates) - 1:
                logger.warning("gemini_retry model=%s status=%s", candidate, res.status_code)
                time.sleep(0.5)
                continue
            break
        except requests.ReadTimeout:
            last_err = "GeminiTimeout"
            if idx < len(candidates) - 1:
                logger.warning("gemini_retry model=%s err=timeout", candidate)
                continue
        except (requests.RequestException, ValueError, KeyError, IndexError) as e:
            last_err = type(e).__name__
            if idx < len(candidates) - 1:
                continue
    raise AIProviderError(last_err)
