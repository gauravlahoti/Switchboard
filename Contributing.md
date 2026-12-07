# Contributing

> One change at a time, every change proven.

## Workflow

1. **Agree the change** first: goal, and any design choice as options, chosen, why, cost.
2. **Tests first**, named after the behaviour they prove.
3. **Build**, keeping rules in code and `policy.toml`, not in prompts.
4. **`make check`** green, with real output shown.
5. **Update** `Changelog.md`, and `CLAUDE.md` if a rule changed.

## Setup

```bash
make setup && make hooks
```

## Conventions

| Topic | Rule |
|---|---|
| File names | No ALL-CAPS; root docs Title case (`Readme.md`, `Security.md`); everything else lowercase. Exceptions: `CLAUDE.md`, `AGENTS.md`, `SKILL.md` |
| Code | Formatted and linted by ruff; a docstring on every module saying what it is for and what it does *not* do |
| Comments | Say *why*, not *what* |
| Branches | `feature/short-topic`, `fix/short-topic` |
| Commits | [Conventional Commits](https://www.conventionalcommits.org): `feat(tour): add voiced guide` |

## Definition of done (every change)

- [ ] `make check` passes
- [ ] Each changed behaviour has a test
- [ ] `Changelog.md` updated
- [ ] Secrets never touched or printed
