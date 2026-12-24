"""The OSPF key that routers use to recognize each other."""

import os
import re
import secrets
from pathlib import Path

# FRR's message-digest keys hold at most 16 characters.
KEY = re.compile(r"[!-~]{1,16}")


class KeyFileError(ValueError):
    """The key file can't be read or its key can't be used."""


def load_or_create_key(path: Path) -> str:
    if not path.exists():
        key = secrets.token_hex(8)
        write_private(path, key + "\n")
        return key
    try:
        key = path.read_text(encoding="utf-8").removesuffix("\n").removesuffix("\r")
    except (OSError, UnicodeDecodeError) as error:
        raise KeyFileError(f"cannot read the OSPF key in {path}") from error
    if not KEY.fullmatch(key):
        raise KeyFileError(f"the OSPF key in {path} must be 1 to 16 plain characters without spaces")
    return key


def write_private(path: Path, text: str) -> None:
    """Create a file that only its owner can read (on Linux; Windows ignores the mode)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with open(handle, "w", encoding="utf-8", newline="\n") as file:
        file.write(text)
