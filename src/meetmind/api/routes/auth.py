"""Account signup and login routes."""

from fastapi import APIRouter, Request, status

from meetmind.api.deps import SessionDependency
from meetmind.api.schemas.auth import AuthResponse, LoginRequest, SignupRequest
from meetmind.services.auth import authenticate_account, register_account

router = APIRouter(prefix="/v1/auth", tags=["authentication"])


@router.post("/signup", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def signup_route(
    request: Request,
    payload: SignupRequest,
    session: SessionDependency,
) -> AuthResponse:
    """Create an account and return its bearer token."""

    return register_account(
        session,
        name=payload.name,
        email=str(payload.email),
        password=payload.password,
        settings=request.app.state.settings,
    )


@router.post("/login", response_model=AuthResponse)
def login_route(
    request: Request,
    payload: LoginRequest,
    session: SessionDependency,
) -> AuthResponse:
    """Authenticate an account and return its bearer token."""

    return authenticate_account(
        session,
        email=str(payload.email),
        password=payload.password,
        settings=request.app.state.settings,
    )
