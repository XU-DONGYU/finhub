"""领域异常：不依赖 FastAPI，由 API 层映射为 HTTP 状态码。"""
from __future__ import annotations


class FinHubError(Exception):
    code = "ERROR"
    status_code = 500

    def __init__(self, message: str, *, detail: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail


class NotFoundError(FinHubError):
    code = "NOT_FOUND"
    status_code = 404


class ValidationError(FinHubError):
    code = "INVALID_ARGUMENT"
    status_code = 400


class DataUnavailableError(FinHubError):
    code = "DATA_UNAVAILABLE"
    status_code = 503


class SourceError(FinHubError):
    code = "SOURCE_ERROR"
    status_code = 502


class SourceRateLimited(SourceError):
    code = "SOURCE_RATE_LIMITED"
    status_code = 429


class ConflictError(FinHubError):
    code = "CONFLICT"
    status_code = 409


class SecurityError(FinHubError):
    code = "FORBIDDEN"
    status_code = 403


class AuthError(FinHubError):
    code = "UNAUTHORIZED"
    status_code = 401


class RateLimitError(FinHubError):
    code = "RATE_LIMITED"
    status_code = 429
