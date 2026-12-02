# Repository Guidelines

## Project Structure & Module Organization

Gemini2API is a Python 3.12+ FastAPI service exposing OpenAI, Claude, and Gemini compatible APIs. `app/main.py` assembles the application; `app/routers/` contains endpoints, `app/models/` request/response schemas, `app/core/` account pooling, streaming, authentication, and protocol logic, and `app/utils/` shared helpers. The admin interface uses plain JavaScript, HTML, and CSS in `static/app/` and `static/components/`. Tests live in `tests/unit/` and `tests/smoke/`, with shared fixtures in `tests/conftest.py`. `refresher/` provides optional browser cookie renewal; `docs/` contains translated documentation. Runtime state belongs in `data/`.

## Build, Test, and Development Commands

Run commands from the repository root inside a virtual environment:

- `pip install -r requirements.txt -r requirements-dev.txt`: install runtime and development dependencies.
- `cp .env.example .env`: create local configuration; configure credentials before starting.
- `python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 5918`: start the development server and admin interface.
- `ruff check .`: run the same correctness lint gate as CI.
- `pytest`: run all tests; `pytest tests/unit/test_responses_protocol.py` targets one module.
- `docker compose up -d`: run the published service image with local configuration and persistent volumes.

The application runs directly from source; there is no Python package build step or frontend bundler.

## Coding Style & Naming Conventions

Use four-space indentation, `snake_case` Python modules/functions, `PascalCase` classes, and uppercase constants. Preserve type annotations and async patterns around network operations. Follow existing JavaScript camelCase and component file naming. Ruff targets Python 3.12 with a 120-character line setting and a limited correctness ruleset; no automatic formatter is configured.

## Testing Guidelines

Use pytest with `test_*.py` modules and `test_*` functions. Add focused regression tests for behavior changes. Reuse fixtures that bypass application startup, mock upstream requests, and isolate persistent state with temporary paths. Tests should not require real Google cookies or live network access. CI requires lint and tests to pass; no coverage percentage is enforced.

## Commit & Pull Request Guidelines

Follow existing prefixes such as `fix(panel):`, `feat(panel):`, and `docs:` with a concise description. Keep commits focused. PR descriptions should explain behavior changes, link relevant issues, and record validation commands/results. Include screenshots for interface changes and update relevant documentation and translations when changing public behavior.

## Security & Configuration

Never commit `.env`, real account cookies, API keys, or `data/` contents. Use the supplied example files. Remember that `data/settings-overrides.json`, written by the admin panel, takes precedence over environment settings.
