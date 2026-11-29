class ProxyError(Exception):
    def __init__(
        self, status: int, code: str, message: str, headers: dict | None = None
    ):
        self.status = status
        self.code = code
        self.message = message
        self.headers = headers or {}


def invalid_key() -> ProxyError:
    return ProxyError(
        401,
        "INVALID_API_KEY",
        "The authentication key is invalid or expired.",
        {"WWW-Authenticate": "Bearer"},
    )
