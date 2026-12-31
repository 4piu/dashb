# Agent instructions

Read [docs/CONTRIBUTING.md](docs/CONTRIBUTING.md) first: setup, layout, the rules the code
relies on, and conventions all apply to you.

## Before you finish

- Python changes: `uv run python -m unittest discover -s tests`
- Web changes: `bun run lint` and `bun run build` in `web-app/`
- SDK changes: `bun run test` in `theme-sdk/`, and `bun run build` in `web-app/`
- Say which checks you ran, and what you could not verify (UI appearance, real
  sensor readings, the packaged exe).

## Do not do without asking

These affect the user's machine or publish something:

- Start the server or GUI when the sensor helper is published, because it raises a
  UAC prompt that nobody may be there to answer.
- Change the user's Dashb settings or startup entry in the registry, or their
  themes under `%APPDATA%\dashb`. Mock these in tests.
- Trigger the release workflow.
