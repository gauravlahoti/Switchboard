# Rules for coding agents

This project's rules live in one file: **[CLAUDE.md](CLAUDE.md)**. Read it before any change and follow it exactly. It applies to every coding agent (Codex, Antigravity, Claude Code and others), not only Claude.

The most important rules:

- Never read or print `.env`. The user fills it in.
- Rules live in code and `policy.toml`, never in a prompt. Jev judges, code decides.
- The safety gate fails closed. Never add a write route that works in public tour mode.
- `make check` must pass before a change is called done.
