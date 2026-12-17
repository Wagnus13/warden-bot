"""
On Windows the token is moved out of .env on the first run and saved in data/token.bin
(the GitHub token used by /update goes to data/github.bin the same way),
encrypted with the Windows account (DPAPI). Copying the folder to another PC or account
doesn't carry a working token. To change it, just put the new token in .env again.
"""
import ctypes
import os
import re
import sys
from pathlib import Path

from core.config import ROOT

TOKEN_FILE = ROOT / "data" / "token.bin"
ENV_FILE = ROOT / ".env"


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _call(func, data: bytes) -> bytes:
    buf = ctypes.create_string_buffer(data, len(data))
    blob_in = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = _Blob()
    # 0x1 = never show a prompt
    if not func(ctypes.byref(blob_in), None, None, None, None, 0x1, ctypes.byref(blob_out)):
        raise OSError("Windows couldn't read the saved token")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.cast(blob_out.pbData, ctypes.c_void_p))


def protect(data: bytes) -> bytes:
    return _call(ctypes.windll.crypt32.CryptProtectData, data)


def unprotect(data: bytes) -> bytes:
    return _call(ctypes.windll.crypt32.CryptUnprotectData, data)


def _clear_env(name: str):
    text = ENV_FILE.read_text(encoding="utf-8") if ENV_FILE.is_file() else ""
    text = re.sub(rf"(?m)^{name}=.*$", f"{name}=", text)
    if "token.bin" not in text:
        text = "# the tokens are saved in data/token.bin and data/github.bin and only work on this PC.\n# to change one, paste the new one below and start the bot.\n" + text
    ENV_FILE.write_text(text, encoding="utf-8")


def _load(name: str, file: Path) -> str:
    value = os.getenv(name, "").strip()
    if sys.platform != "win32":
        return value
    if value:
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(protect(value.encode()))
        if unprotect(file.read_bytes()).decode() == value:
            _clear_env(name)
        return value
    if file.is_file():
        try:
            return unprotect(file.read_bytes()).decode()
        except OSError:
            print(f"The saved {name} is from another PC or Windows account. Paste it in .env again.")
            sys.exit(2)
    return ""


def load_token() -> str:
    return _load("DISCORD_TOKEN", TOKEN_FILE)


def load_github_token() -> str:
    # only used by /update, the bot works fine without it
    return _load("GITHUB_TOKEN", ROOT / "data" / "github.bin")
