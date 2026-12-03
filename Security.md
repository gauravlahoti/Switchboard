# Security

> What we protect, how, and where each guard lives.

## Secrets

| Rule | Guard |
|---|---|
| The TypeSafe key and Google credentials live only in `.env` or Secret Manager | `.env` is git-ignored; `.env.example` holds names only |
| They never reach logs, the page, tool results or the shell | The audit trail holds ids and decisions, not message text; `audit.mask` hides emails and long numbers |
| They never reach git | gitleaks on every commit and in CI (full history) |
| AI assistants never read `.env` | Rule in `CLAUDE.md` and `AGENTS.md` |

## Network

The hosted tour runs in **public tour mode** (`public_mode.py`):

| Rule | Guard |
|---|---|
| Nothing can be changed or run | Only GET and HEAD are answered; anything else gets 403 |
| No key, ever | The hosted copy holds no model key and replays recordings |
| Secrets never reach the build | `.gcloudignore` and `.dockerignore` are allowlists; the Dockerfile copies named folders only |
| Voice clips stay off git | `static/tour/audio/` is git-ignored; clips ship in the Cloud Run image only |
| A small blast radius | Cloud Run max 1 instance, non-root container |
| Owner unlock | Optional passphrase, sent only by the owner's own browser session |

## Agent safety model

| Risk | Guard |
|---|---|
| A message tries to hijack the agent | Jev input guardrail runs first; attacks get a fixed reply with no model call |
| The model asks for a tool the person may not use | The tool is absent from the schema and rejected by the gate (`policy.toml`) |
| A write action on a guess | The safety gate: production and reversibility are policy facts, high-risk tools wait for a named approver |
| No approver, timeout or closed page | The gate fails closed: the action does not run |
| The requester approves their own action | `/api/approve` checks `by` against the approver list and refuses the requester |
| Real-world side effects | Data is synthetic and resets on every server start |

## Data

All people, tickets and numbers are **made up**. No real employee data is ever used.

## Supply chain

- Exact versions locked in `uv.lock`; CI installs with `--locked`.
- Dependabot opens weekly update PRs for Python packages and Actions.
- CI token is read-only. Actions are pinned to exact commit SHAs.

## Reporting

Found a problem? Report it privately on GitHub: the repository's **Security** tab → **Report a vulnerability**. Please don't open a public issue for security problems.
