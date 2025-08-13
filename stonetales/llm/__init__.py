"""LLM adapters for StoneTales.

The subpackage ``stonetales.llm`` defines an abstraction layer for
invoking large language models.  A thin wrapper hides provider
differences so the core application can remain independent of the
specific LLM backend.  The default implementation uses the OpenAI
chat completions API via a simple HTTP call to provide basic
functionality.  Future extensions could integrate the LiteLLM proxy
or Anthropic's Claude models.
"""

from .adapter import StoryLLMAdapter  # noqa: F401
# Expose LiteLLMBackend from adapter for backward compatibility.
# The backend is implemented in ``adapter.py``; this import alias
# preserves the expected name ``litellm_backend`` for callers.
from .adapter import LiteLLMBackend  # noqa: F401