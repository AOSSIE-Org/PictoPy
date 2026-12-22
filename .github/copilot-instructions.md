# Copilot instructions

Follow `AGENTS.md` at the repository root, and the nearest `AGENTS.md` to the file you are
editing (`backend/`, `frontend/`, `frontend/src-tauri/`, and `sync-microservice/` each have
one). Those files are the source of truth for this project's conventions.

The rules contributors' agents break most often:

- Format Python with **black** at 88 columns. **Never run `ruff format`** — Ruff is
  configured here as a linter only, at a 300-column width.
- **Never write `TODO` or `FIXME` comments.** ESLint fails the build on them.
- **Keep comments to one or two lines.** Three or four only for a section separator or a
  reason that needs them. Trim anything longer.
- Run the checks for every area you touched before finishing. `agent-kit/skills/pre-pr-check/`
  lists them in the order CI runs them.
