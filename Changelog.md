# Changelog

Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) · versions follow [SemVer](https://semver.org).

## [Unreleased]

### Added
- Repo standards matching the Agentic Harness repo: `AGENTS.md`, `Security.md`, `Contributing.md`, `License.md`, `.editorconfig`, `.gitattributes`, pre-commit (gitleaks, ruff), GitHub Actions CI, Dependabot, and `make setup / hooks / format / lint / test / check / deploy-tour`.
- Hosted guided tour (`/?tour`) in public read-only mode, with a voiced guide, a slim bottom dock and a dark/light toggle.
- A short cut of the tour (`?cut=short`, about a minute) for recording Reels and Shorts. It opens and closes the same way as the other cuts. Visitors still see only Highlight and Full.
- The Decision Models GIF walks through the four question types and the limits of each model, and `make_video.py` stretches each step to its narration.

### Changed
- `README.md` renamed `Readme.md` (root docs are Title case).

### Fixed
- The tour's welcome card shows sooner on a phone (about 2.6 s to about 2.1 s on Fast 4G, then less again once the recordings were preloaded too): the tour data and the recordings it replays are preloaded and fetched in parallel, not one file after another, and the card fades in quicker.
- Exiting the tour now always stops the narration, even after skipping steps quickly.
