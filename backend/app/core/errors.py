from dataclasses import dataclass
from enum import StrEnum


class ErrorCode(StrEnum):
    VALIDATION_ERROR = "VALIDATION_ERROR"
    INVALID_GEOMETRY = "INVALID_GEOMETRY"
    INVALID_DATE_RANGE = "INVALID_DATE_RANGE"
    UNAUTHORIZED = "UNAUTHORIZED"
    INVALID_CREDENTIALS = "INVALID_CREDENTIALS"
    FORBIDDEN = "FORBIDDEN"
    NOT_FOUND = "NOT_FOUND"
    METHOD_NOT_ALLOWED = "METHOD_NOT_ALLOWED"
    CONFLICT = "CONFLICT"
    IDEMPOTENCY_CONFLICT = "IDEMPOTENCY_CONFLICT"
    INVALID_STATE = "INVALID_STATE"
    LIMIT_EXCEEDED = "LIMIT_EXCEEDED"
    PAYLOAD_TOO_LARGE = "PAYLOAD_TOO_LARGE"
    UNSUPPORTED_MEDIA_TYPE = "UNSUPPORTED_MEDIA_TYPE"
    RATE_LIMITED = "RATE_LIMITED"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    INTERNAL_ERROR = "INTERNAL_ERROR"


ERROR_HTTP_STATUS: dict[ErrorCode, int] = {
    ErrorCode.VALIDATION_ERROR: 400,
    ErrorCode.INVALID_GEOMETRY: 400,
    ErrorCode.INVALID_DATE_RANGE: 400,
    ErrorCode.UNAUTHORIZED: 401,
    ErrorCode.INVALID_CREDENTIALS: 401,
    ErrorCode.FORBIDDEN: 403,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.METHOD_NOT_ALLOWED: 405,
    ErrorCode.CONFLICT: 409,
    ErrorCode.IDEMPOTENCY_CONFLICT: 409,
    ErrorCode.INVALID_STATE: 409,
    ErrorCode.LIMIT_EXCEEDED: 409,
    ErrorCode.PAYLOAD_TOO_LARGE: 413,
    ErrorCode.UNSUPPORTED_MEDIA_TYPE: 415,
    ErrorCode.RATE_LIMITED: 429,
    ErrorCode.PROVIDER_UNAVAILABLE: 503,
    ErrorCode.INTERNAL_ERROR: 500,
}


@dataclass(frozen=True)
class ErrorDetail:
    field: str
    issue: str


class AppError(Exception):
    code: ErrorCode = ErrorCode.INTERNAL_ERROR
    default_message: str = "An unexpected error occurred."

    def __init__(
        self,
        message: str | None = None,
        details: list[ErrorDetail] | None = None,
    ) -> None:
        self.message = message or self.default_message
        self.details = details
        super().__init__(self.message)

    @property
    def http_status(self) -> int:
        return ERROR_HTTP_STATUS[self.code]


class ValidationAppError(AppError):
    code = ErrorCode.VALIDATION_ERROR
    default_message = "The request failed validation."


class InvalidGeometryError(AppError):
    code = ErrorCode.INVALID_GEOMETRY
    default_message = "The supplied geometry is not usable."


class InvalidDateRangeError(AppError):
    code = ErrorCode.INVALID_DATE_RANGE
    default_message = "The supplied date range is not valid."


class UnauthorizedError(AppError):
    code = ErrorCode.UNAUTHORIZED
    default_message = "Authentication is required."


class InvalidCredentialsError(AppError):
    code = ErrorCode.INVALID_CREDENTIALS
    default_message = "Email or password is incorrect."


class ForbiddenError(AppError):
    code = ErrorCode.FORBIDDEN
    default_message = "You do not have permission to perform this action."


class NotFoundError(AppError):
    code = ErrorCode.NOT_FOUND
    default_message = "The requested resource was not found."


class MethodNotAllowedError(AppError):
    code = ErrorCode.METHOD_NOT_ALLOWED
    default_message = "The method is not allowed for this resource."


class ConflictError(AppError):
    code = ErrorCode.CONFLICT
    default_message = "The request conflicts with existing data."


class IdempotencyConflictError(AppError):
    code = ErrorCode.IDEMPOTENCY_CONFLICT
    default_message = "This idempotency key was already used with a different payload."


class InvalidStateError(AppError):
    code = ErrorCode.INVALID_STATE
    default_message = "The resource is not in a state that allows this operation."


class LimitExceededError(AppError):
    code = ErrorCode.LIMIT_EXCEEDED
    default_message = "A usage limit has been reached."


class PayloadTooLargeError(AppError):
    code = ErrorCode.PAYLOAD_TOO_LARGE
    default_message = "The request body is too large."


class UnsupportedMediaTypeError(AppError):
    code = ErrorCode.UNSUPPORTED_MEDIA_TYPE
    default_message = "The request content type is not supported."


class RateLimitedError(AppError):
    code = ErrorCode.RATE_LIMITED
    default_message = "Too many requests. Try again later."

    def __init__(self, message: str | None = None, retry_after_seconds: int = 60) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class ProviderUnavailableError(AppError):
    code = ErrorCode.PROVIDER_UNAVAILABLE
    default_message = "A required external provider is unavailable."

    def __init__(self, message: str | None = None, *, retryable: bool = True) -> None:
        super().__init__(message)
        # Transient outages and not-yet-published archive data retry; a
        # rejected request or malformed response fails identically on every
        # attempt, so it must not.
        self.retryable = retryable


class InternalAppError(AppError):
    code = ErrorCode.INTERNAL_ERROR
    default_message = "An unexpected error occurred."
