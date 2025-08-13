"""
LLM adapter interface
---------------------

This module defines an abstract base class for story generation backends.
Implementations of :class:`StoryLLMAdapter` accept structured inputs
containing timelines, arc summaries and style directives, and return a
coherent narrative.  The goal is to hide the particulars of provider
authentication, request formatting and response parsing behind a
uniform interface.

The StoneTales system uses an LLM to transform factual data into
engaging stories.  According to the LiteLLM documentation, the
library provides a unified interface to call over 100 models through
OpenAI‑style endpoints【90502346154792†L39-L82】.  If the optional
``litellm`` package is not available, the default implementation
falls back to making direct HTTP requests to the OpenAI chat
completions endpoint.
"""

from __future__ import annotations

import json
import os
import time
from abc import ABC, abstractmethod
from typing import Any, Dict, Optional

import httpx
import logging

logger = logging.getLogger(__name__)


class StoryLLMAdapter(ABC):
    """Abstract base class for all story generation backends."""

    @abstractmethod
    def generate_story(self, story_input: Dict[str, Any], style: str) -> str:
        """Generate a narrative from prepared story input.

        Parameters
        ----------
        story_input:
            A dictionary containing arcs, metadata and other fields
            needed for the prompt.  The content must be serialisable
            as JSON.
        style:
            Name of the story style to apply.  Implementations may
            search a prompts directory or otherwise adjust the system
            prompt based on this value.

        Returns
        -------
        str
            The generated story text.
        """
        ...


class LiteLLMBackend(StoryLLMAdapter):
    """Default LLM backend using a simple OpenAI‑style chat API.

    This backend attempts to call a unified LLM API using OpenAI's
    chat completions format.  It supports both the LiteLLM proxy (if
    configured via ``STONETALES_LLM_API_BASE``) and direct calls to
    providers like OpenAI or Anthropic.

    Environment variables:
        STONETALES_LLM_PROVIDER: Name of provider (e.g. ``openai``).
        STONETALES_LLM_MODEL:    Model name (e.g. ``gpt-4o-mini``).
        STONETALES_LLM_API_KEY:  API key for the provider.
        STONETALES_LLM_API_BASE: Optional base URL for the API (e.g. a
                                 LiteLLM proxy or Azure endpoint).

    If the environment lacks the required variables, an
    ``EnvironmentError`` is raised.
    """

    def __init__(self) -> None:
        self.provider = os.environ.get("STONETALES_LLM_PROVIDER", "openai")
        self.model = os.environ.get("STONETALES_LLM_MODEL", "gpt-3.5-turbo")
        self.api_key = os.environ.get("STONETALES_LLM_API_KEY")
        self.api_base = os.environ.get("STONETALES_LLM_API_BASE")
        if not self.api_key:
            raise EnvironmentError(
                "Missing STONETALES_LLM_API_KEY; cannot contact LLM provider"
            )
        # Determine endpoint
        if self.api_base:
            # Use custom base (e.g. LiteLLM proxy).  Provider must be part of the model string.
            self.endpoint = self.api_base.rstrip("/") + "/chat/completions"
        else:
            if self.provider == "openai":
                self.endpoint = "https://api.openai.com/v1/chat/completions"
            elif self.provider == "anthropic":
                self.endpoint = "https://api.anthropic.com/v1/messages"
            else:
                # Generic fallback endpoint; may or may not work
                self.endpoint = f"https://{self.provider}.example.com/v1/chat/completions"

    def _build_prompt(self, story_input: Dict[str, Any], style: str) -> Dict[str, Any]:
        """Construct the chat prompt for the API call.

        The prompt includes a system message describing the behaviour of
        StoneTales, a developer message enforcing the schema and a user
        message containing the JSON payload (the arcs and metadata).
        """
        # Compose system and developer messages.  These define high‑level
        # behaviour and constraints.  A style‑specific prompt can be
        # loaded from stonetales/prompts/<style>_prompt.txt to guide tone.
        system_prompt = (
            "You are 'StoneTales', a historian-storyteller for Dwarf Fortress worlds. "
            "Craft vivid, coherent stories strictly from the supplied facts. Do not invent "
            "proper nouns, dates or relationships. Use era-by-era structure."
        )
        developer_prompt = (
            "Obey the JSON schema provided in the user message. Each era gets: a title, "
            "2–4 paragraphs and a 'key events' list. Respect the requested tone and length. "
            "If a required field is missing, omit it rather than guessing."
        )
        # Load optional style prompt
        style_prompt = None
        prompt_path = os.path.join(os.path.dirname(__file__), '..', 'prompts', f"{style}_prompt.txt")
        if os.path.exists(prompt_path):
            try:
                with open(prompt_path, 'r', encoding='utf-8') as f:
                    style_prompt = f.read().strip()
            except Exception:
                style_prompt = None
        user_content = json.dumps({"style": style, **story_input})
        messages = []
        messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "assistant", "content": developer_prompt})
        if style_prompt:
            messages.append({"role": "assistant", "content": style_prompt})
        messages.append({"role": "user", "content": user_content})
        return {
            "model": self.model,
            "messages": messages,
            "temperature": 0.7,
            "max_tokens": 2048,
        }

    def generate_story(self, story_input: Dict[str, Any], style: str) -> str:
        """Generate a story using the configured LLM provider.

        This implementation first attempts to use the official OpenAI
        Python client if it is available, which handles request
        formatting and rate limiting internally.  If that fails or the
        client is unavailable, it falls back to the LiteLLM SDK (if
        installed) and finally to a direct HTTP call using ``httpx``.
        """
        # Build prompt payload for direct HTTP or litellm usage
        prompt_payload = self._build_prompt(story_input, style)
        messages = prompt_payload["messages"]
        # 1. Try OpenAI Python SDK
        try:
            import openai  # type: ignore
            # Configure API key and base
            openai.api_key = self.api_key
            if self.api_base:
                openai.api_base = self.api_base
            # Rate limiting and retries are handled by openai library
            resp = openai.ChatCompletion.create(
                model=self.model,
                messages=messages,
                max_tokens=prompt_payload.get("max_tokens", 2048),
                temperature=prompt_payload.get("temperature", 0.7),
            )
            return resp["choices"][0]["message"]["content"]
        except ImportError:
            pass
        except Exception as exc:
            # Fall back if call fails
            logger.warning("OpenAI SDK call failed: %s", exc)
        # 2. Try LiteLLM SDK
        try:
            import importlib
            litellm = importlib.import_module("litellm")  # type: ignore
            # Use litellm.completion to unify providers
            # Convert messages to openai format for litellm
            result = litellm.completion(
                model=self.model,
                messages=messages,
                api_key=self.api_key,
                api_base=self.api_base or None,
                max_tokens=prompt_payload.get("max_tokens", 2048),
                temperature=prompt_payload.get("temperature", 0.7),
            )
            return result["choices"][0]["message"]["content"]
        except ImportError:
            pass
        except Exception as exc:
            logger.warning("LiteLLM SDK call failed: %s", exc)
        # 3. Fallback to raw HTTP via httpx
        # Compose headers and payload depending on provider
        headers: Dict[str, str] = {"Content-Type": "application/json"}
        payload: Dict[str, Any] = {}
        if self.provider == "openai" or self.api_base:
            headers["Authorization"] = f"Bearer {self.api_key}"
            payload = prompt_payload
        elif self.provider == "anthropic":
            headers["x-api-key"] = self.api_key
            payload = {
                "model": self.model,
                "messages": messages,
                "max_tokens": prompt_payload.get("max_tokens", 2048),
                "temperature": prompt_payload.get("temperature", 0.7),
                "stream": False,
            }
        else:
            headers["Authorization"] = f"Bearer {self.api_key}"
            payload = prompt_payload
        attempts = 0
        while True:
            attempts += 1
            try:
                with httpx.Client(timeout=60.0) as client:
                    response = client.post(self.endpoint, headers=headers, json=payload)
                if response.status_code == 429 and attempts < 4:
                    retry_after = float(response.headers.get('retry-after', '1'))
                    delay = retry_after if retry_after > 0 else 2 ** attempts
                    time.sleep(delay)
                    continue
                response.raise_for_status()
                data = response.json()
                if self.provider == "openai" or self.api_base:
                    return data["choices"][0]["message"]["content"]
                elif self.provider == "anthropic":
                    return data["content"]
                else:
                    return data.get("choices", [{}])[0].get("message", {}).get("content", "")
            except Exception as exc:
                if attempts >= 3:
                    raise RuntimeError(f"LLM request failed: {exc}") from exc
                time.sleep(2 ** attempts)

