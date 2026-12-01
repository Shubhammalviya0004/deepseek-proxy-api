from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    SecretStr,
    StringConstraints,
    field_validator,
    model_validator,
)

Username = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^[a-z0-9_]{3,32}$")
]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(StrictModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {"email": "developer@example.com", "password": "ExamplePassword42!"}
            ]
        },
    )
    email: EmailStr
    password: SecretStr = Field(min_length=1, max_length=128)

    @field_validator("email", mode="before")
    @classmethod
    def normalize(cls, value):
        return value.strip().lower() if isinstance(value, str) else value


class Register(Login):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "username": "developer1",
                    "email": "developer@example.com",
                    "password": "ExamplePassword42!",
                }
            ]
        },
    )
    username: Username
    password: SecretStr = Field(min_length=8, max_length=128)

    @field_validator("username", mode="before")
    @classmethod
    def normalize_username(cls, value):
        return value.strip().lower() if isinstance(value, str) else value


class PublicUser(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str
    email: str


class MessageResponse(BaseModel):
    message: str = Field(examples=["Logout successful"])


class RenewKeyRequest(StrictModel):
    password: SecretStr = Field(min_length=1, max_length=128)


class RegistrationResponse(MessageResponse):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "message": "Registration successful",
                    "user": {
                        "id": 1,
                        "username": "developer1",
                        "email": "developer@example.com",
                    },
                }
            ]
        }
    )
    user: PublicUser


class KeyResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "auth_key": "YOUR_PROXY_KEY",
                    "token_type": "bearer",
                    "expires_at": "2026-12-28T12:00:00Z",
                    "user": {
                        "id": 1,
                        "username": "developer1",
                        "email": "developer@example.com",
                    },
                    "message": "API key issued successfully",
                }
            ]
        }
    )
    auth_key: str
    token_type: Literal["bearer"] = "bearer"
    expires_at: datetime
    user: PublicUser
    message: str = "API key issued successfully"


class Profile(PublicUser):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "id": 1,
                    "username": "developer1",
                    "email": "developer@example.com",
                    "key_prefix": "proxy_demo",
                    "key_expires_at": "2026-12-28T12:00:00Z",
                    "total_requests": 5,
                    "successful_requests": 3,
                    "failed_requests": 1,
                    "pending_requests": 1,
                    "created_at": "2026-11-28T12:00:00Z",
                }
            ]
        }
    )
    key_prefix: str
    key_expires_at: datetime
    total_requests: int
    successful_requests: int
    failed_requests: int
    pending_requests: int
    created_at: datetime


class Health(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"status": "healthy", "database": "connected"}]}
    )
    status: Literal["healthy", "unhealthy"]
    database: Literal["connected", "unavailable"]


class ErrorDetail(BaseModel):
    code: str
    message: str
    request_id: str


class ErrorResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "error": {
                        "code": "INVALID_API_KEY",
                        "message": "The authentication key is invalid or expired.",
                        "request_id": "req_example",
                    }
                }
            ]
        }
    )
    error: ErrorDetail


class ChatMessage(StrictModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str = Field(min_length=1, max_length=1048576)
    name: str | None = Field(None, max_length=64, pattern=r"^[a-zA-Z0-9_-]+$")
    tool_call_id: str | None = Field(None, max_length=128)

    @model_validator(mode="after")
    def valid_message(self):
        if not self.content.strip():
            raise ValueError("Message content must not be empty")
        if self.role == "tool" and not self.tool_call_id:
            raise ValueError("Tool messages require tool_call_id")
        if self.role != "tool" and self.tool_call_id:
            raise ValueError("tool_call_id is only supported for tool messages")
        return self


class StreamOptions(StrictModel):
    include_usage: bool = False


class Thinking(StrictModel):
    type: Literal["enabled", "disabled"]


class ChatRequest(StrictModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {"prompt": "Explain FastAPI", "stream": False},
                {"messages": [{"role": "user", "content": "Hello"}], "stream": True},
            ]
        },
    )
    prompt: str | None = Field(None, min_length=1, max_length=1048576)
    messages: list[ChatMessage] | None = Field(None, min_length=1, max_length=10000)
    model: Literal["deepseek-flash", "deepseek-v4-pro"] | None = None
    stream: bool = False
    temperature: float | None = Field(None, ge=0, le=2)
    top_p: float | None = Field(None, gt=0, le=1)
    max_tokens: int | None = Field(None, ge=1, le=393216)
    stop: str | list[str] | None = None
    stream_options: StreamOptions | None = None
    thinking: Thinking | None = None
    reasoning_effort: Literal["none", "low", "high", "max"] | None = None

    @model_validator(mode="after")
    def valid_request(self):
        if (self.prompt is None) == (self.messages is None):
            raise ValueError("Provide exactly one of prompt or messages")
        if self.prompt is not None and not self.prompt.strip():
            raise ValueError("Prompt must not be blank")
        if self.stream_options is not None and not self.stream:
            raise ValueError("stream_options requires streaming")
        if self.stop is not None:
            values = [self.stop] if isinstance(self.stop, str) else self.stop
            if not 1 <= len(values) <= 16 or any(
                not x or len(x.encode()) > 512 for x in values
            ):
                raise ValueError("Invalid stop sequences")
        return self

    def upstream_payload(self, default_model: str, max_messages: int) -> dict:
        from app.core.exceptions import ProxyError

        if self.messages is not None and len(self.messages) > max_messages:
            raise ProxyError(422, "INVALID_REQUEST", "Too many conversation messages.")
        payload = self.model_dump(exclude_none=True, exclude={"prompt"})
        payload["model"] = self.model or default_model
        if self.prompt is not None:
            payload["messages"] = [{"role": "user", "content": self.prompt}]
        return payload
