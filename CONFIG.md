# StoneTales Configuration

StoneTales reads configuration from environment variables and, in the
future, an optional configuration file.  This document describes the
available options.

## Environment Variables

* **STONETALES_API_URL** – base URL of the DF‑Storyteller API (e.g.
  `http://127.0.0.1:20350/api`).  This may also be provided via
  `--api-url` on the CLI.
* **STONETALES_LLM_PROVIDER** – name of the LLM provider to use
  (default `openai`).  Other providers (e.g. `anthropic`) may be
  supported via the LiteLLM gateway【90502346154792†L39-L82】.
* **STONETALES_LLM_MODEL** – identifier of the model to request from
  the provider (default `gpt-3.5-turbo`).
* **STONETALES_LLM_API_KEY** – API key for the provider.  This value
  must be set in order to generate stories; without it StoneTales
  will fall back to summarising arcs.
* **STONETALES_LLM_API_BASE** – optional base URL for the LLM API
  endpoint (e.g. a LiteLLM proxy server).  When set the provider
  name is taken from the model string.

## Configuration File

A configuration file is not yet implemented, but a future version of
StoneTales will support a `stonetales.toml` file with the same keys
as the environment variables.  File values will override defaults
but can be overridden on the command line.