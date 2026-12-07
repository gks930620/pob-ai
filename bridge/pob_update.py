"""Keep the bundled Path of Building current without git and without downloading it all again.

PoB publishes a manifest (manifest.xml) with the SHA-1 of every file of a release; its own
updater compares that list with the files on disk and fetches only what changed. This does
the same for our copy, which is laid out like PoB's source tree:

    part "default" -> pob/            part "runtime" -> pob/runtime/
    part "program" -> pob/src/        part "tree"    -> pob/src/
"""
from __future__ import annotations

import hashlib
import json
import re
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
POB_DIR = ROOT / "pob"
REPO = "PathOfBuildingCommunity/PathOfBuilding"
RAW = f"https://raw.githubusercontent.com/{REPO}"
AGENT = "pob-bridge updater"
FOLDER = {"default": "", "runtime": "runtime/", "program": "src/", "tree": "src/"}
# needed by the bridge but not part of PoB's release list
EXTRA = ["src/HeadlessWrapper.lua", "src/_SimpleGraphic.def.lua"]
FILE = re.compile(r'<File\s+name="([^"]+)"\s+part="([^"]+)"(?:\s+runtime="([^"]+)")?\s+sha1="([0-9a-f]{40})"')


def fetch(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def local_version() -> str:
    """Version of the PoB copy on disk, like "2.69.0" ("" when unknown)."""
    try:
        m = re.search(r'<Version number="([^"]+)"', (POB_DIR / "manifest.xml").read_text(encoding="utf-8"))
        return m.group(1) if m else ""
    except OSError:
        return ""


def latest_tag() -> str:
    """Newest PoB release, like "v2.69.0"."""
    return json.loads(fetch(f"https://api.github.com/repos/{REPO}/releases/latest", 30).decode("utf-8"))["tag_name"]


def entries(manifest: str) -> list[tuple[str, str]]:
    """(path below pob/, sha1) for every file of a release that Windows needs."""
    out = []
    for name, part, runtime, sha1 in FILE.findall(manifest):
        if part in FOLDER and runtime in ("", "win32"):
            # names stay as the repository spells them ("Path{space}of{space}Building.exe")
            out.append((FOLDER[part] + name, sha1))
    return out


def matches(data: bytes, sha1: str) -> bool:
    """PoB lists the hash of the Windows form of a text file, while the download has plain
    line ends; like PoB's own updater, accept either."""
    if hashlib.sha1(data).hexdigest() == sha1:
        return True
    return len(data) < (64 << 20) and hashlib.sha1(data.replace(b"\n", b"\r\n")).hexdigest() == sha1


def same_on_disk(path: Path, sha1: str) -> bool:
    try:
        return matches(path.read_bytes(), sha1)
    except OSError:
        return False


def update(tag: str, progress=None) -> dict:
    """Bring pob/ to release `tag`, downloading only files that differ.
    progress(done, total, name) is called as files arrive. Returns counts."""
    manifest = fetch(f"{RAW}/{tag}/manifest.xml").decode("utf-8")
    wanted = entries(manifest)
    if len(wanted) < 500:
        raise RuntimeError("The release file list looks incomplete; nothing was changed.")
    changed = [(rel, sha) for rel, sha in wanted if not same_on_disk(POB_DIR / rel, sha)]
    changed += [(rel, "") for rel in EXTRA]
    # download everything first: a failed download must leave the working copy as it was
    staging = POB_DIR / ".update"
    staging.mkdir(parents=True, exist_ok=True)
    for i, (rel, sha) in enumerate(changed):
        if progress:
            progress(i, len(changed), rel)
        data = fetch(f"{RAW}/{tag}/{urllib.parse.quote(rel)}", 180)
        if sha and not matches(data, sha):
            raise RuntimeError(f"Download of {rel} was damaged; nothing was changed. Try again.")
        target = staging / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    for rel, _ in changed:
        target = POB_DIR / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        (staging / rel).replace(target)
    (POB_DIR / "manifest.xml").write_text(manifest, encoding="utf-8", newline="\n")
    import shutil
    shutil.rmtree(staging, ignore_errors=True)
    if progress:
        progress(len(changed), len(changed), "")
    return {"version": tag.lstrip("v"), "files": len(changed), "checked": len(wanted)}


if __name__ == "__main__":
    import sys
    tag = sys.argv[1] if len(sys.argv) > 1 else latest_tag()
    print(f"PoB on disk: {local_version() or '?'}; target: {tag}")
    print(update(tag, lambda d, t, n: print(f"\r  {d}/{t} {n[:60]:60s}", end="", flush=True)))
