"""Open the Path of Building window with Korean support and the own-AI panel.

    python start_pob.py        (or double-click the desktop icon made by install.py)

Press F2 (or the AI button, top right) to let the own AI tidy the passive tree of the build shown.
Builds are saved in pob/src/Builds (this copy of PoB runs from source).
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
POB_DIR = ROOT / "pob"
EXE = POB_DIR / "runtime" / "Path{space}of{space}Building.exe"
LAUNCHER = POB_DIR / "src" / "BridgeLaunch.lua"
STATE = ROOT / ".pob_gui.json"
TITLE = "Path of Building + AI"


def lua_str(path: Path) -> str:
    return '"' + path.as_posix().replace('"', '\\"') + '"'


def start() -> subprocess.Popen | None:
    if not EXE.exists():
        raise SystemExit("Path of Building이 아직 없습니다. 설치.bat을 먼저 실행해 주세요.")
    sys.path.insert(0, str(ROOT / "bridge"))
    # One window at a time: a second one would take over the connection file of the first,
    # and the AI panel of the first would stop answering.
    from pob_engine import GuiEngine
    if GuiEngine.connect():
        import progress_win
        progress_win.tell(TITLE, "Path of Building이 이미 켜져 있습니다.\n\n작업 표시줄에서 열려 있는 창을 눌러 주세요.")
        return None
    STATE.unlink(missing_ok=True)
    # First line mirrors Launch.lua so the PoB launcher accepts the script.
    LAUNCHER.write_text(
        "#@ SimpleGraphic\n"
        f"BRIDGE_DIR = {lua_str(ROOT / 'bridge')}\n"
        f"BRIDGE_STATE_FILE = {lua_str(STATE)}\n"
        'dofile(BRIDGE_DIR .. "/gui_bridge.lua")\n',
        encoding="utf-8",
    )
    offer_update()
    first_run_icon()
    generated = ROOT / "bridge" / "generated"
    if (generated / "hangul.png").exists() and (generated / "ko.lua").exists():
        prepare()
    else:  # first start on this PC, or the first one after an update
        import progress_win
        progress_win.run(TITLE, "처음 실행 준비 중입니다",
                         "한글 글꼴과 게임 공식 한글 사전을 만들고 있습니다.\n1~2분 걸리며, 다음부터는 바로 켜집니다.",
                         lambda say: prepare())
    pob = subprocess.Popen([str(EXE), str(LAUNCHER)], cwd=str(POB_DIR / "runtime"))
    # Background helper that runs the own AI for the panel inside the window
    subprocess.Popen([sys.executable, "-X", "utf8", str(ROOT / "bridge" / "ai_agent.py"), str(pob.pid)],
                     cwd=str(ROOT), creationflags=0x08000000 | 0x00000200)  # no console, own process group
    return pob


def prepare() -> None:
    ensure_korean_font()
    ensure_korean_dictionary()


def first_run_icon() -> None:
    """Put the icon on the desktop the first time, so the folder never has to be opened again."""
    done = ROOT / "bridge" / "generated" / "icon_made"
    try:  # made for this folder already? (moving the folder makes the old icon point nowhere)
        if done.read_text(encoding="utf-8").strip() == str(ROOT):
            return
    except OSError:
        pass
    try:
        sys.path.insert(0, str(ROOT))
        import install
        install.create_shortcut()
        done.parent.mkdir(exist_ok=True)
        done.write_text(str(ROOT), encoding="utf-8")
    except Exception:
        pass  # only a convenience


def offer_app_update(seen: dict) -> bool:
    """Offer the newest release of our own files (not PoB). True when files were replaced.
    Copies installed from the zip only; a git checkout is left to git."""
    try:
        import app_update
        import progress_win
        if app_update.is_dev():
            return False
        new = app_update.latest(6)
    except Exception:
        return False  # offline, or no release published yet
    have = app_update.local_version()
    if not app_update.newer(new["version"], have) or seen.get("skipped_app") == new["version"]:
        return False  # the same, or this copy is ahead of the last release
    if not progress_win.ask(TITLE, f"PoB + AI 새 버전이 나왔습니다.\n\n현재 {have or '?'}  →  새 버전 {new['version']}\n\n"
                                   "지금 업데이트할까요? 바뀐 파일만 내려받습니다."):
        seen["skipped_app"] = new["version"]  # 업데이트.bat does it any time
        return False
    try:
        progress_win.run(TITLE, "PoB + AI 업데이트 중", "바뀐 파일을 확인하고 있습니다.",
                         lambda say: app_update.update(new, lambda d, t, n: say(f"{d} / {t} 파일\n{n[-48:]}")))
    except Exception as ex:
        progress_win.tell(TITLE, f"업데이트하지 못했습니다. 기존 버전으로 계속합니다.\n\n{ex}", error=True)
        return False
    (ROOT / "bridge" / "generated" / "ko.lua").unlink(missing_ok=True)  # the dictionary builder may have changed
    return True


def offer_update() -> None:
    """Once a day, see whether Path of Building has a newer release (a new league usually
    brings one) and offer to fetch the files that changed. Never blocks the start."""
    import datetime
    import json
    note = ROOT / "bridge" / "generated" / "update_check.json"
    today = datetime.date.today().isoformat()
    try:
        seen = json.loads(note.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        seen = {}
    if seen.get("checked") == today:
        return
    if offer_app_update(seen):
        # our own files changed under the running program: start again with the new ones
        subprocess.Popen([sys.executable, "-X", "utf8", str(Path(__file__).resolve())], cwd=str(ROOT))
        raise SystemExit(0)
    try:
        import pob_update
        import progress_win
        have = pob_update.local_version()
        tag = json.loads(pob_update.fetch(f"https://api.github.com/repos/{pob_update.REPO}/releases/latest", 6))["tag_name"]
    except Exception:
        # offline or GitHub unreachable: try again at the next start, but keep a "no" to our own update
        try:
            note.parent.mkdir(exist_ok=True)
            note.write_text(json.dumps(seen), encoding="utf-8")
        except OSError:
            pass
        return
    seen["checked"] = today
    if have and tag.lstrip("v") != have and seen.get("skipped") != tag:
        if progress_win.ask(TITLE, f"Path of Building 새 버전이 나왔습니다.\n\n현재 {have}  →  새 버전 {tag.lstrip('v')}\n\n"
                                   "지금 업데이트할까요? 바뀐 파일만 내려받습니다."):
            try:
                progress_win.run(TITLE, "Path of Building 업데이트 중", "바뀐 파일을 확인하고 있습니다.",
                                 lambda say: pob_update.update(tag, lambda d, t, n: say(f"{d} / {t} 파일\n{n[-48:]}")))
                (ROOT / "bridge" / "generated" / "ko.lua").unlink(missing_ok=True)  # new league, new game text
            except Exception as ex:
                progress_win.tell(TITLE, f"업데이트하지 못했습니다. 기존 버전으로 계속합니다.\n\n{ex}", error=True)
        else:
            seen["skipped"] = tag  # do not ask again for this release; 업데이트.bat does it any time
    note.parent.mkdir(exist_ok=True)
    note.write_text(json.dumps(seen), encoding="utf-8")


def ensure_korean_font() -> None:
    """PoB cannot draw Korean by itself; build the glyph sheet once per PC."""
    if (ROOT / "bridge" / "generated" / "hangul.png").exists():
        return
    try:
        sys.path.insert(0, str(ROOT / "bridge"))
        import gen_hangul_font
        gen_hangul_font.main()
    except (Exception, SystemExit) as ex:  # PoB still works, Korean just shows as codes
        print(f"Korean text support is unavailable: {ex}")


def ensure_korean_dictionary() -> None:
    """English -> Korean game terms for the language button; built once per PC."""
    if (ROOT / "bridge" / "generated" / "ko.lua").exists():
        return
    try:
        sys.path.insert(0, str(ROOT / "bridge"))
        import gen_korean
        gen_korean.main()
    except (Exception, SystemExit) as ex:  # the button then only translates the interface
        print(f"Korean dictionary is unavailable: {ex}")


if __name__ == "__main__":
    try:
        if start():
            print("Path of Building is starting.")
    except SystemExit as ex:
        if ex.code in (0, None):  # an ordinary end, e.g. handing over to the updated program
            raise
        if sys.stdout is None or not sys.stdout.isatty():
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, f"Path of Building을 시작하지 못했습니다.\n\n{ex}", "PoB + AI", 0x10)
        raise
    except BaseException as ex:  # started from the desktop icon there is no console: show the problem in a box
        if sys.stdout is None or not sys.stdout.isatty():
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, f"Path of Building을 시작하지 못했습니다.\n\n{ex}", "PoB + AI", 0x10)
        raise
