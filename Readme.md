# CampusFix

A campus issue reporting and tracking system. Students report broken facilities, the system assigns each report to the least-busy staff member, staff move it through a fixed lifecycle, and every change is recorded in an audit log. An AI assistant answers questions about issues and statistics using live database tools.

Built for CSE 3206 (Software Engineering Sessional), RUET.

## Features

- Registration with e-mail verification, login (JWT), password reset
- Roles: student, faculty, staff, admin (admin only for whitelisted e-mails)
- Report, search, filter and paginate issues (8 categories, 4 priorities)
- Automatic assignment to the staff member with the fewest active jobs
- Lifecycle: Open, In progress, Resolved, Closed, with role checks on each step
- Comments, toggle voting and a per-issue audit history
- Web dashboard served at `/ui/` (light and dark theme)
- AI assistant: OpenAI first, local Ollama second, offline notice last

## Tech stack

Python, FastAPI, SQLAlchemy, PostgreSQL, Alembic, PyJWT, pwdlib (Argon2), vanilla JavaScript frontend, pytest.

## Getting started

```bash
python -m venv venv
venv\Scripts\activate            # Linux/macOS: source venv/bin/activate
pip install -r requirements.txt
pip install fastapi-mail openai httpx "pwdlib[bcrypt]" pytest pytest-cov
```

Create a `.env` file (never commit it) with:

```
DATABASE_HOST=  DATABASE_PORT=  DATABASE_NAME=  DATABASE_USERNAME=  DATABASE_PASSWORD=
SECRET_KEY=  ALGORITHM=  ACCESS_TOKEN_EXPIRE_MINUTES=
ADMIN_ONE=  ADMIN_TWO=
MAIL_USERNAME=  MAIL_PASSWORD=  MAIL_FROM=  MAIL_PORT=  MAIL_SERVER=
```

Optional for the assistant: `OPENAI_API_KEY`, `OPENAI_MODEL`, `OLLAMA_BASE_URL`, `OLLAMA_MODEL`.

Create the schema and run the app:

```bash
alembic upgrade head
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000/ui/ (API docs at `/docs`).

## Database migrations

Schema changes go through Alembic:

```bash
alembic revision --autogenerate -m "describe the change"
alembic upgrade head
alembic downgrade -1
```

## Tests

```bash
pytest tests --cov=app --cov-report=term-missing
```

Tests use a temporary PostgreSQL database created and dropped automatically, with e-mail and AI calls mocked. Current result: 36 passed, 83% coverage.

## Project structure

```
app/
  routers/        authenticate.py, issue.py, chat.py
  services/       issue_service.py, chat_service.py, ai_provider.py, chat_tools/
  models.py       SQLAlchemy tables
  schemas.py      Pydantic request/response models
  oAuth.py        tokens, verification and reset e-mail
alembic/          migration revisions
frontend/         browser UI (HTML, CSS, JS)
tests/            pytest suite
```

## Design patterns

Singleton (settings, engine), Facade (chat and issue services), Chain of Responsibility (AI provider fallback), State (guarded issue lifecycle).

## Git workflow

- Branches: `feature/<name>`, `fix/<name>`, `test/<name>`, `docs/<name>`
- Commits: `<type>(<scope>): <summary>` with type feat, fix, test, docs, refactor or chore
- Every change reaches `main` through a reviewed pull request

## AI tools

State here which AI tools were used in this project and for which parts.
