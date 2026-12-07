"""One-step setup for the PoB bridge.

    python install.py              download PoB, self-test, register with Claude Code
    python install.py --desktop    also register with the Claude Desktop app
    python install.py --no-register   download and self-test only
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


def register_desktop() -> None:
    cfg = Path(os.environ.get("APPDATA", "")) / "Claude" / "claude_desktop_config.json"
    if not cfg.parent.is_dir():
        print("[--] Claude Desktop not found; skipped.")
        return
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


def main() -> None:
    args = set(sys.argv[1:])
    check_environment()
    get_pob()
    self_test()
    if "--no-register" not in args:
        register_claude_code()
        if "--desktop" in args:
            register_desktop()
    print("\nDone. In Claude, paste a build link or code and ask about it.")


if __name__ == "__main__":
    main()
