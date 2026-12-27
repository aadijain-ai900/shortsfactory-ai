---
trigger: always_on
description: Enforce cloud-first secret handling, zero committed credentials, banned deprecated model endpoints, and safe logging.
---

# Security, Secrets & Model Policy

1. **Environment Variables Only**: Load `GEMINI_API_KEY`, YouTube OAuth client JSON / refresh token, and webhook URLs exclusively from environment variables (configured in Antigravity **Project Settings > Environment** or **GitHub Actions Secrets**).
2. **No Local Secret Persistence**: NEVER write `.env`, `token.json`, or `client_secrets*.json` files into the repository tree. Keep them in `.gitignore`.
3. **Redacted Logging**: NEVER print, log, or embed API keys, OAuth tokens, refresh tokens, client secrets, or webhook URLs inside `state.json`, `logs.jsonl`, dashboard responses, or tracebacks.
4. **Banned Deprecated Models**: NEVER configure or invoke:
   - `veo-3.1-*` preview models
   - legacy `imagen-*` models
   - `gemini-4-argon`
5. **Config-Driven Models**: Read all active Gemini model identifiers strictly from `config/channel.yaml` (`gemini-3.8-flash`, `gemini-omni-1.2-flash`, `gemini-3.8-flash-tts`, `gemini-nano-banana-2.1` or explicitly configured successors).
6. **No Arbitrary Code Execution in Dashboard**: Validate stage names, run IDs, and file paths against safe allowlists to prevent path traversal when serving artifacts from `runs/`.
