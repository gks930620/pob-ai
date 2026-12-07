"""One-step setup for the PoB bridge.

    python install.py              download PoB, self-test, register with Claude Code
    python install.py --desktop    also register with the Claude Desktop app
    python install.py --no-register   download and self-test only
    python install.py --update     move PoB to its newest release (new league data), then self-test
"""
from __future__ import annotations

import json
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
POB_DIR = ROOT / "pob"
POB_TAG = "v2.69.0"
POB_REPO = "https://github.com/PathOfBuildingCommunity/PathOfBuilding.git"
SERVER = ROOT / "bridge" / "server.py"
TEST_BUILD = POB_DIR / "spec" / "TestBuilds" / "3.13" / "Dual Wield Cospris CoC.xml"


def fail(msg: str) -> None:
    print(f"\n[X] {msg}")
    sys.exit(1)


def check_environment() -> None:
    if sys.platform != "win32":
        fail("Windows only: the bridge loads PoB's Windows LuaJIT (lua51.dll).")
    if struct.calcsize("P") * 8 != 64:
        fail("64-bit Python is required.")
    if sys.version_info < (3, 10):
        fail("Python 3.10 or newer is required.")
    print(f"[ok] Python {sys.version.split()[0]} (64-bit)")


def get_pob() -> None:
    if (POB_DIR / "src" / "HeadlessWrapper.lua").exists():
        print(f"[ok] PoB source already present: {POB_DIR}")
        return
    if not shutil.which("git"):
        fail("git is required to download Path of Building. Install Git for Windows and run again.")
    print(f"[..] Downloading Path of Building {POB_TAG} (about 1.2 GB, takes a few minutes)")
    r = subprocess.run(["git", "clone", "--depth", "1", "--branch", POB_TAG, POB_REPO, str(POB_DIR)])
    if r.returncode != 0:
        fail("Download failed. Check your internet connection and run again.")
    print("[ok] PoB downloaded")


def update_app() -> None:
    """Bring our own files (bridge, Korean tables, starters) to the newest release.
    A problem here is only reported: the PoB update below is still worth doing."""
    sys.path.insert(0, str(ROOT / "bridge"))
    import app_update
    if app_update.is_dev():
        print("[ok] Git checkout: our own files are updated with git, not here")
        return
    try:
        new = app_update.latest()
        if new["version"] == app_update.local_version():
            print(f"[ok] PoB + Claude is already the newest release ({new['version']})")
            return
        result = app_update.update(new, lambda d, t, n: print(f"     {d}/{t} {n[:70]}") if n else None)
    except Exception as ex:
        print(f"[!] Could not update PoB + Claude itself: {ex}")
        return
    (ROOT / "bridge" / "generated" / "ko.lua").unlink(missing_ok=True)
    print(f"[ok] PoB + Claude is now {result['version']} ({result['files']} files changed)")


def update_pob() -> None:
    """Move the PoB copy to the newest release so it knows the current league. Only files
    that changed are downloaded (no git needed). Saved builds (pob/src/Builds) are not touched."""
    sys.path.insert(0, str(ROOT / "bridge"))
    import pob_update
    try:
        tag, now = pob_update.latest_tag(), pob_update.local_version()
    except Exception as ex:
        fail(f"Could not ask GitHub for the newest PoB release: {ex}")
    if tag.lstrip("v") == now:
        print(f"[ok] PoB is already the newest release ({tag})")
        return
    print(f"[..] Updating Path of Building {now or '?'} -> {tag.lstrip('v')} (close the PoB window first)")
    try:
        result = pob_update.update(tag, lambda d, t, n: print(f"     {d}/{t} {n[:70]}") if d % 25 == 0 else None)
    except Exception as ex:
        fail(f"Update failed: {ex}")
    # dictionaries built from game data are rebuilt on the next start
    (ROOT / "bridge" / "generated" / "ko.lua").unlink(missing_ok=True)
    print(f"[ok] PoB is now {result['version']} ({result['files']} files changed). The self-test below shows whether the bridge still fits.")


def self_test() -> None:
    print("[..] Starting the PoB engine")
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]);"
        "from pob_engine import PobEngine; e = PobEngine(); e.load_file(sys.argv[2]);"
        "print('RESULT', e.call('info')['mainSkill'], round(e.call('key_stats')['CombinedDPS']))"
    )
    r = subprocess.run([sys.executable, "-X", "utf8", "-c", code, str(ROOT / "bridge"), str(TEST_BUILD)],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    line = next((l for l in r.stdout.splitlines() if l.startswith("RESULT")), None)
    if r.returncode != 0 or not line:
        print(r.stdout[-1500:], r.stderr[-1500:])
        fail("The PoB engine did not start.")
    print(f"[ok] Engine works (test build: {line[7:]} DPS)")


def register_claude_code() -> None:
    claude = shutil.which("claude")
    if not claude:
        print("[--] Claude Code CLI not found; skipped. Install Claude Code, then run this again.")
        return
    subprocess.run([claude, "mcp", "remove", "--scope", "user", "pob"], capture_output=True)
    r = subprocess.run([claude, "mcp", "add", "--scope", "user", "pob", "--",
                        sys.executable, "-X", "utf8", str(SERVER)], capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        print("[--] Could not register with Claude Code. Add it manually (see README).")
    else:
        print("[ok] Registered with Claude Code (all folders). Restart Claude Code to use it.")


def desktop_config() -> Path | None:
    """Where the Claude Desktop app keeps its settings: the classic installer uses
    %APPDATA%\\Claude, the Microsoft Store version a folder inside its app package."""
    folders = [Path(os.environ.get("APPDATA", "")) / "Claude"]
    packages = Path(os.environ.get("LOCALAPPDATA", "")) / "Packages"
    if packages.is_dir():
        folders += [p / "LocalCache" / "Roaming" / "Claude" for p in sorted(packages.glob("Claude_*"))]
    for folder in folders:
        if folder.is_dir():
            return folder / "claude_desktop_config.json"
    return None


def register_desktop() -> None:
    cfg = desktop_config()
    if not cfg:
        print("[--] Claude Desktop not found; skipped.")
        return
    print(f"[..] Claude Desktop settings: {cfg}")
    data = {}
    if cfg.exists():
        try:
            data = json.loads(cfg.read_text(encoding="utf-8") or "{}")
        except json.JSONDecodeError:
            fail(f"{cfg} is not valid JSON; fix it or add the server manually (see README).")
        shutil.copy2(cfg, cfg.with_suffix(".json.bak"))
    data.setdefault("mcpServers", {})["pob"] = {"command": sys.executable, "args": ["-X", "utf8", str(SERVER)]}
    cfg.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    print("[ok] Registered with Claude Desktop. Quit and reopen the app to use it.")


def create_shortcut() -> None:
    """A desktop icon, so the program is started like any other: double-click, no command line."""
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    runner = pythonw if pythonw.exists() else Path(sys.executable)
    icon = POB_DIR / "runtime" / "Path{space}of{space}Building.exe"
    script = (
        "$desk = [Environment]::GetFolderPath('Desktop'); "
        "$link = Join-Path $desk 'Path of Building (Claude).lnk'; "
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($link); "
        f"$s.TargetPath = '{runner}'; $s.Arguments = '-X utf8 \"{ROOT / 'start_pob.py'}\"'; "
        f"$s.WorkingDirectory = '{ROOT}'; $s.IconLocation = '{icon},0'; "
        "$s.Description = 'Path of Building + Claude'; $s.Save(); Write-Output $link"
    )
    r = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True)
    if r.returncode != 0 or not r.stdout.strip():
        print("[--] Could not make the desktop icon. Start with: python start_pob.py")
    else:
        print(f"[ok] Desktop icon made: {r.stdout.strip()}")


def main() -> None:
    args = set(sys.argv[1:])
    check_environment()
    get_pob()
    if "--update" in args:
        update_app()
        update_pob()
    self_test()
    if "--no-register" not in args:
        register_claude_code()
        if "--desktop" in args:
            register_desktop()
    if "--no-shortcut" not in args and "--no-register" not in args:
        create_shortcut()
    print("\nDone. Double-click 'Path of Building (Claude)' on the desktop to start.")


if __name__ == "__main__":
    main()
