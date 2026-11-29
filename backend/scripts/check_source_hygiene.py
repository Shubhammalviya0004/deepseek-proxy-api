"""Scan authored text and built frontend assets without printing matching secrets."""

import re
from pathlib import Path

from app.core.config import Settings

ROOT = Path(__file__).resolve().parents[2]
EXCLUDED = {
    ".ruff_cache",
    ".venv",
    "venv",
    "node_modules",
    ".npm-cache",
    ".pytest_cache",
    "__pycache__",
    ".git",
    "data",
}
EXTENSIONS = {
    ".py",
    ".js",
    ".jsx",
    ".json",
    ".css",
    ".html",
    ".md",
    ".txt",
    ".svg",
    ".mako",
}


def main():
    credential = Settings().deepseek_api_key.get_secret_value()
    suspects = []
    scanned = 0
    for path in ROOT.rglob("*"):
        if not path.is_file() or EXCLUDED.intersection(path.relative_to(ROOT).parts):
            continue
        if path.name.startswith(".env") or path.suffix not in EXTENSIONS:
            continue
        content = path.read_text(encoding="utf-8", errors="replace")
        scanned += 1
        if (credential and credential in content) or re.search(
            r"sk-[A-Za-z0-9_-]{24,}", content
        ):
            suspects.append(str(path.relative_to(ROOT)))
    assert not suspects, "Credential-like content found in: " + ", ".join(suspects)
    print(
        f"PASS: scanned {scanned} authored/build files; no configured company credential or API-key pattern found."
    )
    if not credential:
        print(
            "No company credential is configured; pattern scanning and test-fixture leak checks provide verification."
        )


if __name__ == "__main__":
    main()
