"""
/update downloads the newest code from GitHub and restarts the bot.
Things that belong to this PC (data/, .env, .venv) are never touched, and config.json
keeps its local values, only new keys are added.
Before replacing anything the current code goes to data/previous.zip, and data/rollback.py
(run by start.bat) puts it back if the new version can't stay up.
"""
import io
import json
import os
import subprocess
import sys
import zipfile

import aiohttp

from core.config import ROOT

DATA = ROOT / "data"
STATE = DATA / "update.json"
BACKUP = DATA / "previous.zip"
ROLLBACK = DATA / "rollback.py"
NEVER_REPLACE = {"data", ".env", ".venv", ".git", "__pycache__"}

ROLLBACK_SCRIPT = '''\
# Written by /update, start.bat runs it before the bot.
# If the last update didn't get the bot running after 3 tries, the old code goes back.
import json, sys, zipfile
from pathlib import Path

data = Path(__file__).resolve().parent
state_file = data / "update.json"
try:
    state = json.loads(state_file.read_text())
except (OSError, ValueError):
    sys.exit(0)
if not state.get("pending"):
    sys.exit(0)
state["starts"] = state.get("starts", 0) + 1
if state["starts"] > 3 and (data / "previous.zip").is_file():
    with zipfile.ZipFile(data / "previous.zip") as z:
        z.extractall(data.parent)
    state.update(pending=False, rolled_back=state.get("version"), version=state.get("previous"), starts=0)
    print("The new version kept crashing, went back to the previous one.")
state_file.write_text(json.dumps(state))
'''


class UpdateError(Exception):
    pass


def read_state() -> dict:
    try:
        return json.loads(STATE.read_text())
    except (OSError, ValueError):
        return {}


def write_state(**changes):
    state = read_state()
    state.update(changes)
    DATA.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=2))


def short(sha) -> str:
    return (sha or "unknown")[:7]


async def _get(url: str, token: str, as_json=True):
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=120)) as session:
        async with session.get(url, headers=headers) as resp:
            if resp.status in (401, 403):
                raise UpdateError("GitHub refused the token. It may have expired, make a new one and put it in .env as GITHUB_TOKEN.")
            if resp.status == 404:
                raise UpdateError("GitHub can't find the repo or branch. Check update_repo in config.json.")
            if resp.status != 200:
                raise UpdateError(f"GitHub answered {resp.status}, try again in a bit.")
            return await resp.json() if as_json else await resp.read()


async def latest(repo: str, branch: str, token: str) -> tuple:
    data = await _get(f"https://api.github.com/repos/{repo}/commits/{branch}", token)
    return data["sha"], data["commit"]["message"].splitlines()[0]


async def download(repo: str, sha: str, token: str) -> bytes:
    return await _get(f"https://api.github.com/repos/{repo}/zipball/{sha}", token, as_json=False)


def _code_files():
    for folder, dirs, files in os.walk(ROOT):
        rel_folder = os.path.relpath(folder, ROOT)
        top = rel_folder.split(os.sep)[0]
        if top in NEVER_REPLACE:
            dirs[:] = []
            continue
        dirs[:] = [d for d in dirs if d not in NEVER_REPLACE]
        for name in files:
            rel = os.path.normpath(os.path.join(rel_folder, name))
            if rel in NEVER_REPLACE or rel == "config.json" or name.endswith((".zip", ".tmp")):
                continue
            yield rel


def backup():
    DATA.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(BACKUP, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in _code_files():
            z.write(ROOT / rel, rel)
    ROLLBACK.write_text(ROLLBACK_SCRIPT, encoding="utf-8")


def restore():
    if BACKUP.is_file():
        with zipfile.ZipFile(BACKUP) as z:
            z.extractall(ROOT)


def _merge(local: dict, new: dict) -> dict:
    # local values win, the new version only adds keys that are missing here
    out = dict(new)
    for key, value in local.items():
        if isinstance(value, dict) and isinstance(new.get(key), dict):
            out[key] = _merge(value, new[key])
        else:
            out[key] = value
    return out


def install(archive: bytes) -> bool:
    """Writes the new code over the old one. Returns True if requirements.txt changed."""
    old_reqs = (ROOT / "requirements.txt").read_bytes() if (ROOT / "requirements.txt").is_file() else b""
    with zipfile.ZipFile(io.BytesIO(archive)) as z:
        for info in z.infolist():
            # GitHub puts everything inside an "owner-repo-sha/" folder
            rel = info.filename.split("/", 1)[1] if "/" in info.filename else ""
            if not rel or info.is_dir():
                continue
            if rel.split("/")[0] in NEVER_REPLACE or rel.startswith(".env"):
                continue
            target = ROOT / rel
            if ".." in rel.split("/"):
                continue
            content = z.read(info)
            if rel == "config.json":
                local = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
                content = json.dumps(_merge(local, json.loads(content)), indent=2, ensure_ascii=False).encode()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
    return (ROOT / "requirements.txt").read_bytes() != old_reqs


def install_requirements():
    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r", str(ROOT / "requirements.txt")], timeout=600)
