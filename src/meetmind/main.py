"""FastAPI application factory and route wiring."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

from meetmind import __version__
from meetmind.api.errors import meetmind_error_handler
from meetmind.api.routes.auth import router as auth_router
from meetmind.api.routes.health import router as health_router
from meetmind.api.routes.jobs import router as jobs_router
from meetmind.api.routes.meetings import router as meetings_router
from meetmind.api.routes.people import router as people_router
from meetmind.config import get_settings
from meetmind.db.session import create_session_factory
from meetmind.delivery.gmail import create_configured_gmail_sender
from meetmind.delivery.smtp import create_configured_email_sender
from meetmind.errors import MeetMindError
from meetmind.ingestion.audio.transcriber import create_configured_transcriber
from meetmind.logging_config import setup_logging
from meetmind.processing.agentic import AgenticMeetingExtractor
from meetmind.processing.providers import create_configured_extractor


def create_app() -> FastAPI:
    """Create and configure the MeetMind FastAPI application."""

    settings = get_settings()
    setup_logging()
    app = FastAPI(title=settings.app_name, version=__version__)
    web_index = Path(__file__).parent / "web" / "static" / "index.html"

    def serve_web_app() -> FileResponse:
        """Serve the browser application at its client-side page routes."""

        return FileResponse(web_index)

    app.add_api_route("/", serve_web_app, include_in_schema=False)
    app.state.settings = settings
    app.state.session_factory = create_session_factory(settings.database_url)
    provider_keys = (
        settings.google_api_key,
        settings.google_api_key_1,
        settings.google_api_key_2,
        settings.google_api_key_3,
        settings.google_api_key_4,
        settings.google_api_key_5,
        settings.groq_api_key,
        settings.groq_api_key1,
        settings.openai_api_key,
    )
    configured_extractor = create_configured_extractor(settings) if any(provider_keys) else None
    app.state.analysis_extractor = (
        AgenticMeetingExtractor(configured_extractor)
        if configured_extractor is not None
        else None
    )
    app.state.transcriber = (
        create_configured_transcriber(settings)
        if settings.groq_api_key or settings.groq_api_key1
        else None
    )
    app.state.email_sender = (
        create_configured_gmail_sender(settings)
        or create_configured_email_sender(settings)
    )
    app.state.analysis_model = settings.gemini_model
    app.add_exception_handler(MeetMindError, meetmind_error_handler)
    app.include_router(auth_router)
    app.include_router(health_router)
    app.include_router(meetings_router)
    app.include_router(people_router)
    app.include_router(jobs_router)
    for page in (
        "login",
        "signup",
        "dashboard",
        "meetings",
        "participants",
        "capture",
        "transcript",
        "insights",
        "follow-ups",
        "settings",
    ):
        app.add_api_route(f"/{page}", serve_web_app, include_in_schema=False)
    return app


app = create_app()
