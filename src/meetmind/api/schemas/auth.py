"""Authentication request and response contracts."""

from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class SignupRequest(BaseModel):
    """Create an account with a name, email, and password."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    email: EmailStr
    password: str = Field(min_length=12, max_length=256)


class LoginRequest(BaseModel):
    """Authenticate an account using email and password."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class AuthAccountResponse(BaseModel):
    """Public account details returned after authentication."""

    id: UUID
    name: str
    email: EmailStr


class AuthResponse(BaseModel):
    """Short-lived bearer token and account details."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int
    account: AuthAccountResponse
