"""Keep our own files (the bridge, the Korean tables, the .bat starters) current.

Works like pob_update does for Path of Building: every release publishes a list of our
files with their SHA-1 (app_manifest.json); a copy that was installed from the zip
compares that list with what it has and fetches only the files that differ, so nobody
has to download the big zip again.

A developer checkout (a folder with .git) is never touched: git is the updater there.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = "gks930620/pob-ai"
LATEST = f"https://github.com/{REPO}/releases/latest/download/app_manifest.json"
RAW = f"https://raw.githubusercontent.com/{REPO}"
MANIFEST = ROOT / "app_manifest.json"
# what a release consists of besides bridge/*.py and bridge/*.lua
TOP = ["VERSION", "사용법.txt", "start_pob.py", "install.py", "README.md", "실행.bat", "설치.bat", "업데이트.bat", "사용자_문서",
       # Easy PoB (its own screen and saves) and the tree search of the own AI that it uses
       "쉬운PoB.bat", "easy_pob", "자체AI/탐색/search.lua",
       # the trained model as plain numbers and the code that runs it without PyTorch
       "자체AI/모델",
       # suggestions for items and gems, priced on the trade site at the moment they are made
       "자체AI/추천"]
SKIP = ("__pycache__", "builds")   # folders that are made while running, never shipped


def fetch(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "pob-bridge updater"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def digest(data: bytes) -> str:
    """SHA-1 of the text with plain line ends, so a Windows checkout and a download agree."""
    return hashlib.sha1(data.replace(b"\r\n", b"\n")).hexdigest()


def our_files(root: Path = ROOT) -> list[str]:
    """Paths (with /) of every file that belongs to a release."""
    out = []
    for name in TOP:
        p = root / name
        if p.is_dir():
            out += [f.relative_to(root).as_posix() for f in sorted(p.rglob("*"))
                    if f.is_file() and not any(part in SKIP for part in f.relative_to(root).parts)]
        elif p.is_file():
            out.append(name)
    out += [f"bridge/{f.name}" for f in sorted((root / "bridge").iterdir()) if f.suffix in (".py", ".lua")]
    return out


def build_manifest(root: Path = ROOT) -> dict:
    version = (root / "VERSION").read_text(encoding="utf-8").strip()
    return {"version": version, "tag": "v" + version,
            "files": {rel: digest((root / rel).read_bytes()) for rel in our_files(root)}}


def is_dev() -> bool:
    return (ROOT / ".git").exists()


def local() -> dict:
    try:
        return json.loads(MANIFEST.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def local_version() -> str:
    return local().get("version", "")


def newer(new: str, have: str) -> bool:
    """Is version "new" later than "have"? An unreadable or missing "have" counts as older."""
    def parts(v: str):
        return [int(x) for x in v.split(".")]
    try:
        return parts(new) > parts(have)
    except ValueError:
        return new != have


def latest(timeout: int = 30) -> dict:
    """The file list of the newest release."""
    new = json.loads(fetch(LATEST, timeout).decode("utf-8"))
    if not isinstance(new.get("files"), dict) or not new.get("tag") or not new.get("version"):
        raise RuntimeError("The release file list is not readable.")
    for rel in new["files"]:
        parts = rel.split("/")
        if rel.startswith("/") or ":" in rel or "\\" in rel or ".." in parts or parts[0] in ("pob", "python"):
            raise RuntimeError(f"The release file list names a file outside the program: {rel}")
    return new


def update(new: dict, progress=None) -> dict:
    """Bring our files to release `new` (from latest()). Downloads everything first, so a
    failed download leaves the working copy as it was. Returns counts."""
    if is_dev():
        raise RuntimeError("This folder is a git checkout; update it with git.")
    old = local()
    changed = []
    for rel, sha in new["files"].items():
        try:
            same = digest((ROOT / rel).read_bytes()) == sha
        except OSError:
            same = False
        if not same:
            changed.append((rel, sha))
    staging = ROOT / ".app_update"
    shutil.rmtree(staging, ignore_errors=True)
    for i, (rel, sha) in enumerate(changed):
        if progress:
            progress(i, len(changed), rel)
        data = fetch(f"{RAW}/{new['tag']}/{urllib.parse.quote(rel)}", 120).replace(b"\r\n", b"\n")
        if digest(data) != sha:
            raise RuntimeError(f"Download of {rel} was damaged; nothing was changed. Try again.")
        if rel.lower().endswith(".bat"):  # cmd.exe reads Korean batch files reliably only with Windows line ends
            data = data.replace(b"\n", b"\r\n")
        target = staging / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    for rel, _ in changed:
        target = ROOT / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        (staging / rel).replace(target)
    removed = [rel for rel in old.get("files", {}) if rel not in new["files"]]
    for rel in removed:
        (ROOT / rel).unlink(missing_ok=True)
    MANIFEST.write_text(json.dumps(new, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    shutil.rmtree(staging, ignore_errors=True)
    if progress:
        progress(len(changed), len(changed), "")
    return {"version": new["version"], "files": len(changed), "removed": len(removed)}
