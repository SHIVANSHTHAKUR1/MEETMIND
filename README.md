# MeetMind

**Agentic AI-Based Meeting Intelligence and Personalized Follow-up System**

MeetMind turns meeting recordings or transcripts into structured meeting outcomes, including topics, questions, answers, decisions, action items, contributions, and takeaways. It stores results per account and can prepare participant-specific follow-up email drafts for review.

## Features

- Create meetings and manage participants and attendance.
- Import a speaker-labelled transcript or upload audio for transcription.
- Optionally connect to AgentCall for meeting transcript events.
- Analyze transcripts in chunks and resume eligible interrupted analysis jobs.
- Review saved transcript segments and extracted meeting knowledge.
- Generate participant-specific email drafts and approve them before delivery.
- Keep account meetings and participant directories isolated.

## Requirements

- Python 3.11 or 3.12
- [uv](https://docs.astral.sh/uv/)
- Git
- Optional: provider credentials for AI analysis, audio transcription, AgentCall, or email delivery

## Run locally (Windows PowerShell)

Clone the repository and enter its folder:

```powershell
git clone https://github.com/SHIVANSHTHAKUR1/MEETMIND.git
Set-Location MEETMIND
```

Install the application and development dependencies:

```powershell
uv sync --extra dev
New-Item -ItemType Directory -Force data | Out-Null
```

Create a private `.env` file in the project root for local settings. At minimum, set `LEGACY_OWNER_EMAIL` to the account you will use for local setup. Keep `.env` private; it is excluded from Git. Configure `AUTH_SECRET_KEY` with a random value of at least 32 characters outside development. Add provider keys only when you want to use those integrations:

```dotenv
ENVIRONMENT=development
LEGACY_OWNER_EMAIL=you@example.com
AUTH_SECRET_KEY=<a-random-secret-of-at-least-32-characters>

# Optional: AI analysis
GOOGLE_API_KEY=<your-provider-key>
# GROQ_API_KEY=<your-provider-key>
# OPENAI_API_KEY=<your-provider-key>

# Optional: audio transcription and integrations
# GROQ_STT_MODEL=whisper-large-v3-turbo
# AGENTCALL_API_KEY=<your-agentcall-key>
```

Apply the database migrations, activate the configured owner account, and start the server:

```powershell
uv run alembic upgrade head
uv run python -m meetmind.auth_cli
uv run uvicorn meetmind.main:app --reload
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000) to use the web interface or [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) to explore the API. The owner setup command prompts for a password locally; it does not take a password from a command-line argument.

For a new account, use the signup page. The email configured as `LEGACY_OWNER_EMAIL` is reserved for the locally activated owner account.

## Provider configuration

Provider credentials are optional and must be configured locally, never committed:

- **Analysis:** configure a supported Google, Groq, or OpenAI API key.
- **Audio transcription:** configure `GROQ_API_KEY` or `GROQ_API_KEY1`.
- **AgentCall:** configure `AGENTCALL_API_KEY` when using that integration.
- **Email:** configure Gmail OAuth or SMTP settings. Keep live sending disabled until the sender is intentionally configured and tested.

External provider availability, model access, and billing are controlled by the respective provider accounts. Review extracted results and email drafts before relying on or sending them.

## Development checks

Run the test suite:

```powershell
uv run pytest
```

Run linting and static type checks:

```powershell
uv run ruff check .
uv run mypy src
```

Or run the project check target:

```powershell
make check
```

## Project layout

```text
src/meetmind/
  api/             REST routes, dependencies, and schemas
  db/              SQLAlchemy models and database setup
  delivery/        Gmail and SMTP adapters
  domain/          Meeting, transcript, and extraction models
  ingestion/       Transcript and audio input adapters
  personalization/ Participant context and email drafts
  processing/      Transcript chunking and AI extraction
  services/        Application use cases and orchestration
tests/             Automated tests
migrations/        Alembic database migrations
```

## Data and security

Local databases, uploaded audio, environment files, credentials, and generated artifacts must not be committed. Use synthetic or authorized meeting data for development and testing. Do not place API keys, passwords, access tokens, or private transcripts in source files, screenshots, logs, or test fixtures.

## Current limitations

- Analysis quality depends on transcript accuracy and the configured external model.
- Chunk token sizing uses an estimate rather than a model-specific tokenizer.
- Audio transcription does not itself guarantee speaker diarization; speaker labels may need to be mapped or corrected.
- Email provider acceptance does not necessarily confirm delivery to a recipient's inbox.
