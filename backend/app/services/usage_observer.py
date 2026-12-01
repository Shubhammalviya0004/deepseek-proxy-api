"""Extract bounded provider metadata while leaving JSON/SSE bytes untouched."""
import json


def extract_metadata(data):
    if not isinstance(data, dict):
        return {}
    result = {}
    model = data.get("model")
    if isinstance(model, str) and 0 < len(model) <= 100:
        result["upstream_model"] = model
    usage = data.get("usage")
    if not isinstance(usage, dict):
        return result
    names = {"prompt_tokens": "prompt_tokens", "completion_tokens": "completion_tokens",
             "total_tokens": "total_tokens", "prompt_cache_hit_tokens": "cache_hit_tokens",
             "prompt_cache_miss_tokens": "cache_miss_tokens"}
    details = usage.get("completion_tokens_details")
    if isinstance(details, dict):
        usage = {**usage, "reasoning_tokens": details.get("reasoning_tokens")}
        names["reasoning_tokens"] = "reasoning_tokens"
    for source, destination in names.items():
        value = usage.get(source)
        if type(value) is int and 0 <= value <= 2**63 - 1:
            result[destination] = value
    return result


def parse_json_metadata(body):
    try:
        return extract_metadata(json.loads(body))
    except (ValueError, TypeError, UnicodeDecodeError, RecursionError):
        return {}


def usage_status(metadata, completed):
    fields = ("prompt_tokens", "completion_tokens", "total_tokens")
    present = sum(field in metadata for field in fields)
    if present == 0:
        return "unavailable"
    consistent = present == 3 and metadata["prompt_tokens"] + metadata["completion_tokens"] == metadata["total_tokens"]
    return "complete" if consistent and completed else "partial"


class SSEUsageObserver:
    """Parse bounded SSE events across arbitrary byte boundaries without changing output."""
    def __init__(self, max_event_bytes=262144):
        self.pending = bytearray()
        self.lines = []
        self.size = 0
        self.overflow = False
        self.skip_line = False
        self.max_event_bytes = max_event_bytes
        self.metadata = {}
        self.done = False
        self.after_cr = False

    def feed(self, chunk):
        for byte in chunk:
            if byte == 10 and self.after_cr:
                self.after_cr = False
                continue
            self.after_cr = byte == 13
            if byte in (10, 13):
                line = bytes(self.pending)
                self.pending.clear()
                if self.skip_line:
                    self.skip_line = False
                    continue
                self._line(line)
            elif not self.skip_line:
                if len(self.pending) < self.max_event_bytes:
                    self.pending.append(byte)
                else:
                    self.pending.clear()
                    self.skip_line = True
                    self.overflow = True

    def _line(self, line):
        if not line:
            if not self.overflow and self.lines:
                data = b"\n".join(self.lines)
                if data == b"[DONE]":
                    self.done = True
                else:
                    self.metadata.update(parse_json_metadata(data))
            self.lines.clear()
            self.size = 0
            self.overflow = False
        elif not self.overflow and (line == b"data" or line.startswith(b"data:")):
            value = line[5:] if line.startswith(b"data:") else b""
            if value.startswith(b" "):
                value = value[1:]
            self.size += len(value)
            if self.size > self.max_event_bytes:
                self.lines.clear()
                self.overflow = True
            else:
                self.lines.append(value)
