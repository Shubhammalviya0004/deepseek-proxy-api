import json
import logging


class MetadataFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        # Only explicitly allowlisted metadata can enter application logs.
        output = {"level": record.levelname, "event": record.getMessage()}
        for field in (
            "request_id",
            "user_id",
            "api_key_id",
            "status_code",
            "duration_ms",
            "is_streaming",
            "completion_status",
        ):
            if hasattr(record, field):
                output[field] = getattr(record, field)
        return json.dumps(output)


def configure_logging(level: str) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(MetadataFormatter())
    logger = logging.getLogger("proxy")
    logger.handlers = [handler]
    logger.setLevel(level)
    logger.propagate = False
    # Do not log network URLs, headers, payloads or underlying exception messages.
    for name in ("httpx", "httpcore", "sqlalchemy.engine"):
        logging.getLogger(name).setLevel(logging.WARNING)
