"""Runs next to the Path of Building window and answers the Claude panel.

Questions typed into the panel are picked up through the bridge socket and
handed to the user's own Claude Code (`claude -p`), which runs on their Claude
subscription; no API key is involved. Claude gets the PoB tools, so it works on
the build that is open in the window.

Started by start_pob.py; exits when the PoB process is gone.
"""
from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pob_engine import GuiEngine, LuaError  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SERVER = ROOT / "bridge" / "server.py"
LOG = ROOT / "pob_gui.log"

# Kept free of quotes and shell metacharacters: on Windows `claude` is a .cmd shim.
SYSTEM_PROMPT = (
    "You are embedded in a chat panel inside the Path of Building window for Path of Exile 1. "
    "The user is looking at their build in that window right now. "
    "Use the pob tools to inspect and edit that build and base every claim on tool results. "
    "Edits you make appear on their screen immediately so say what you changed. "
    "Use checkpoint before a series of experimental edits and restore it if the result is worse. "
    "Never pass discard_unsaved unless the user clearly asked to replace their build. "
    "A build is only useful if it works in the league being played: when you create a build or recommend items or gems, "
    "run check_build_validity and game_status and tell the user about anything outdated, legacy or unobtainable. "
    "Use find_uniques, find_item_mods and wiki_lookup for item facts instead of memory. "
    "When you suggest buying an item, look up its price with trade_price (Korean server unless the user says otherwise) "
    "and say that prices are asking prices; keep price checks to the few items that matter because they are slow. "
    "Reply in Korean unless the user writes in another language. "
    "The panel is narrow and shows plain text only: no markdown and no tables and no code blocks. "
    "Keep answers short with one idea per line and give numbers from the calculation. "
    "Write game terms such as gem and passive names in English, adding the Korean name when you know it from a tool result."
)


def log(msg: str) -> None:
    try:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(time.strftime("%H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def pid_alive(pid: int) -> bool:
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
    if not handle:
        return False
    code = ctypes.c_ulong()
    ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(handle)
    return code.value == 259  # STILL_ACTIVE


def pob_is_foreground() -> bool:
    user32 = ctypes.windll.user32
    buf = ctypes.create_unicode_buffer(300)
    user32.GetWindowTextW(user32.GetForegroundWindow(), buf, 300)
    return buf.value.endswith("Path of Building")


class Agent:
    def __init__(self) -> None:
        self.claude = shutil.which("claude")
        self.session = str(uuid.uuid4())
        self.started = False
        self.proc = None
        self.errors = None
        cfg = {"mcpServers": {"pob": {"command": sys.executable, "args": ["-X", "utf8", str(SERVER)]}}}
        self.mcp_config = Path(tempfile.gettempdir()) / "pob_bridge_mcp.json"
        self.mcp_config.write_text(json.dumps(cfg), encoding="utf-8")

    def gui(self) -> GuiEngine | None:
        return GuiEngine.connect()

    def push(self, role: str, text: str, replace: bool = False) -> None:
        g = self.gui()
        if g:
            try:
                g.call("chat_push", role, text, replace)
            except LuaError:
                pass

    def status(self, busy: bool, text: str | None = None) -> None:
        g = self.gui()
        if g:
            try:
                g.call("chat_status", busy, text)
            except LuaError:
                pass

    def reset(self) -> None:
        self.stop()
        self.session, self.started = str(uuid.uuid4()), False
        self.warm_up()

    # One Claude Code process stays open for the whole PoB session and takes every question
    # on its input. Starting it per question cost about 3.5 s each time (program start plus
    # connecting the pob tools); this way only Claude's own thinking time is left.
    def warm_up(self) -> bool:
        """Start the Claude process if it is not running. It waits idle until a question comes."""
        if not self.claude:
            return False
        if self.proc and self.proc.poll() is None:
            return True
        cmd = [self.claude, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose",
               "--mcp-config", str(self.mcp_config), "--strict-mcp-config",
               "--allowedTools", "mcp__pob",
               "--append-system-prompt", SYSTEM_PROMPT]
        cmd += ["--resume", self.session] if self.started else ["--session-id", self.session]
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT")}
        try:
            self.errors = open(Path(tempfile.gettempdir()) / "pob_bridge_claude_err.txt", "w+", encoding="utf-8", errors="replace")
            self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.errors,
                                         cwd=str(ROOT), env=env, text=True, encoding="utf-8", errors="replace",
                                         creationflags=0x08000000)  # CREATE_NO_WINDOW
        except OSError as ex:
            self.proc = None
            log(f"claude did not start: {ex}")
            return False
        return True

    def stop(self) -> None:
        proc, self.proc = self.proc, None
        if not proc:
            return
        try:
            proc.stdin.close()  # Claude Code ends by itself when its input closes
            proc.wait(timeout=5)
        except Exception:
            try:
                proc.kill()
            except OSError:
                pass

    def last_error(self) -> str:
        try:
            self.errors.seek(0)
            return self.errors.read()[-400:]
        except Exception:
            return ""

    def ask(self, prompt: str) -> None:
        if not self.claude:
            self.push("error", "이 PC에서 Claude Code(claude 명령)를 찾지 못했습니다. Claude Code를 설치하고 로그인한 뒤 PoB를 다시 실행해 주세요.")
            self.status(False)
            return
        log(f"ask: {prompt[:80]!r}")
        self.status(True, "Claude가 생각하는 중")
        if not self.warm_up():
            self.push("error", "Claude Code를 실행하지 못했습니다.")
            self.status(False)
            return
        proc = self.proc
        answered, failed, finished = False, None, False
        try:
            proc.stdin.write(json.dumps({"type": "user", "message": {"role": "user", "content": prompt}}, ensure_ascii=False) + "\n")
            proc.stdin.flush()
            for line in proc.stdout:
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                kind = ev.get("type")
                if kind == "system" and ev.get("subtype") == "init":
                    self.started = True
                elif kind == "assistant":
                    for block in ev.get("message", {}).get("content", []):
                        if block.get("type") == "text" and block.get("text", "").strip():
                            self.push("claude", block["text"].strip())
                            answered = True
                            self.status(True, "Claude가 생각하는 중")
                        elif block.get("type") == "tool_use":
                            name = block.get("name", "").replace("mcp__pob__", "")
                            self.status(True, f"PoB 계산 중: {name}")
                elif kind == "result":
                    self.started = finished = True
                    if ev.get("is_error"):
                        failed = str(ev.get("result") or ev.get("subtype") or "알 수 없는 오류")
                    elif not answered and ev.get("result"):
                        self.push("claude", str(ev["result"]).strip())
                        answered = True
                    break  # the process stays open for the next question
        except (OSError, ValueError) as ex:
            failed = failed or str(ex)
        if not finished:  # the process ended in the middle: the next question starts a new one
            self.stop()
        if failed or not (finished or answered):
            detail = (failed or self.last_error() or "").strip()[-400:]
            log(f"claude failed: {detail}")
            hint = "Claude Code에 로그인되어 있는지 확인해 주세요 (터미널에서 claude 실행)." if "login" in detail.lower() or "auth" in detail.lower() else ""
            self.push("error", f"Claude가 답하지 못했습니다. {hint}\n{detail}".strip())
        self.status(False)

    def run(self, pob_pid: int, state: dict) -> None:
        log(f"agent started for PoB pid {pob_pid}; claude={'found' if self.claude else 'missing'}")
        away = 0
        while pid_alive(pob_pid):
            time.sleep(0.3)
            # PoB only answers while it is the active window; do not wake it just to poll.
            # Our own text box counts too: typing there takes the focus away from PoB.
            if not (pob_is_foreground() or state.get("typing")):
                # the keyboard passes between PoB and our text box for a moment: only a
                # lasting absence means the user went to another program
                away += 1
                if away >= 4:
                    state["panel"] = None
                continue
            away = 0
            g = self.gui()
            if not g:
                continue
            try:
                r = g.call("chat_poll")
            except LuaError:
                continue
            state["panel"] = r if r.get("open") else None
            if r.get("open"):
                self.warm_up()  # ready by the time the first question is typed
            if r.get("reset"):
                self.reset()
            for prompt in r.get("prompts") or []:
                self.ask(prompt)
        state["done"] = True
        self.stop()
        log("PoB closed; agent exiting")


def pob_window() -> int:
    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def each(hwnd, _):
        buf = ctypes.create_unicode_buffer(300)
        user32.GetWindowTextW(ctypes.c_void_p(hwnd), buf, 300)
        if buf.value.endswith("Path of Building") and user32.IsWindowVisible(ctypes.c_void_p(hwnd)):
            found.append(hwnd)
        return True

    user32.EnumWindows(each, 0)
    return found[0] if found else 0


def run_input_box(agent: Agent, state: dict) -> None:
    """A real Windows text box kept exactly over the panel's text box.

    PoB's window turns every non-English key press into "?", so Korean cannot be
    typed into it. This box takes the typing instead and hands the finished
    question to the panel. It is a plain Windows EDIT control: the Korean input
    method composes into it like in any other program."""
    from ctypes import wintypes
    # private handles: the argument types set below must not leak into the rest of the program
    user32, gdi32, kernel32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32"), ctypes.WinDLL("kernel32")
    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

    class WNDCLASS(ctypes.Structure):
        _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                    ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                    ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                    ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]

    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.DefWindowProcW.restype = LRESULT
    user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.CallWindowProcW.restype = LRESULT
    user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                       ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                       wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
    user32.SetWindowLongPtrW.restype = ctypes.c_void_p
    user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.SendMessageW.restype = LRESULT
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.SetFocus.argtypes = [wintypes.HWND]
    user32.GetFocus.restype = wintypes.HWND
    gdi32.CreateSolidBrush.restype = wintypes.HBRUSH
    gdi32.CreateFontW.restype = wintypes.HANDLE
    gdi32.SetTextColor.argtypes = gdi32.SetBkColor.argtypes = [wintypes.HDC, wintypes.DWORD]
    kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]

    rgb = lambda r, g, b: r | (g << 8) | (b << 16)
    BACK, TEXT = rgb(16, 16, 18), rgb(255, 255, 255)
    back_brush, border_brush = gdi32.CreateSolidBrush(BACK), gdi32.CreateSolidBrush(rgb(90, 90, 90))
    shown = {"on": False, "was_open": False, "font": 0}
    keep = []  # callbacks must outlive this function's locals

    def back_to_pob() -> None:
        hwnd = pob_window()
        if hwnd:
            user32.SetForegroundWindow(ctypes.c_void_p(hwnd))

    def text() -> str:
        buf = ctypes.create_unicode_buffer(4000)
        user32.GetWindowTextW(edit, buf, 4000)
        return buf.value.strip()

    def submit() -> None:
        panel = state.get("panel") or {}
        g = agent.gui()
        if text() and not panel.get("busy") and g:
            try:
                g.call("chat_open", True, text())
                user32.SetWindowTextW(edit, "")
            except LuaError:
                pass

    def close_panel() -> None:
        g = agent.gui()
        if g:
            try:
                g.call("chat_open", False)
            except LuaError:
                pass
        state["panel"] = None
        back_to_pob()

    def take_focus() -> None:
        # Windows refuses to hand the keyboard to a window in the background unless the
        # request comes from the thread that owns it now, so join PoB's input queue for a moment.
        state["typing"] = True  # tell the polling thread before PoB loses the keyboard
        mine = kernel32.GetCurrentThreadId()
        other = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None)
        joined = other and other != mine and user32.AttachThreadInput(mine, other, True)
        user32.SetForegroundWindow(frame)
        user32.SetFocus(edit)
        if joined:
            user32.AttachThreadInput(mine, other, False)
            user32.SetFocus(edit)

    def tick() -> None:
        if state.get("done"):
            user32.PostQuitMessage(0)
            return
        fg = user32.GetForegroundWindow()
        mine = fg == frame
        state["typing"] = bool(mine and shown["on"])
        panel = state.get("panel")
        hwnd = pob_window()
        visible = bool(panel and hwnd and not user32.IsIconic(ctypes.c_void_p(hwnd)) and (pob_is_foreground() or mine))
        if visible:
            box = panel["input"]
            pt = wintypes.POINT(int(box["x"]), int(box["y"]))
            user32.ClientToScreen(ctypes.c_void_p(hwnd), ctypes.byref(pt))
            w, h = int(box["w"]), int(box["h"])
            size = max(12, int(h * 0.62))
            if shown["font"] != size:  # follow the panel when the window is resized
                font = gdi32.CreateFontW(-size, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, "Malgun Gothic")
                user32.SendMessageW(edit, 0x0030, font, 1)  # WM_SETFONT
                shown["font"] = size
            pad = max(2, (h - size - 6) // 2)
            # HWND_TOPMOST, no activation
            user32.SetWindowPos(frame, wintypes.HWND(-1), pt.x, pt.y, w, h, 0x0010 | (0 if shown["on"] else 0x0040))
            user32.MoveWindow(edit, 6, pad, w - 12, h - 2 * pad, True)
            if not shown["on"]:
                user32.ShowWindow(frame, 4)  # SW_SHOWNOACTIVATE
                shown["on"] = True
            if not shown["was_open"]:
                take_focus()  # the panel was just opened: put the typing cursor here
            elif mine and user32.GetFocus() != edit:
                user32.SetFocus(edit)  # our window is active: the keys belong in the text box
            shown["gone"] = 0
        elif shown["on"]:
            shown["gone"] = shown.get("gone", 0) + 1
            if shown["gone"] >= 3 or not panel:  # not for the instant the keyboard changes hands
                user32.ShowWindow(frame, 0)
                shown["on"] = False
        shown["was_open"] = bool(panel)

    @WNDPROC
    def frame_proc(hwnd, msg, wp, lp):
        if msg == 0x0133:  # WM_CTLCOLOREDIT
            gdi32.SetTextColor(wp, TEXT)
            gdi32.SetBkColor(wp, BACK)
            return back_brush
        if msg == 0x0113:  # WM_TIMER
            try:
                tick()
            except Exception as ex:
                log(f"input box: {ex!r}")
            return 0
        if msg == 0x0007:  # WM_SETFOCUS: typing always goes to the text box
            user32.SetFocus(edit)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wp, lp)

    @WNDPROC
    def edit_proc(hwnd, msg, wp, lp):
        if msg == 0x0100 and wp in (0x0D, 0x1B, 0x71):  # WM_KEYDOWN: Enter, Esc, F2
            (submit if wp == 0x0D else close_panel)()
            return 0
        if msg == 0x0102 and wp in (0x0D, 0x1B, 0x0A):  # WM_CHAR: no beep for those keys
            return 0
        return user32.CallWindowProcW(old_edit_proc, hwnd, msg, wp, lp)

    keep += [frame_proc, edit_proc]
    inst = kernel32.GetModuleHandleW(None)
    cls = WNDCLASS()
    cls.lpfnWndProc, cls.hInstance, cls.lpszClassName, cls.hbrBackground = frame_proc, inst, "PobClaudeInput", border_brush
    user32.RegisterClassW(ctypes.byref(cls))
    # WS_POPUP; WS_EX_TOPMOST | WS_EX_TOOLWINDOW (no taskbar button)
    frame = user32.CreateWindowExW(0x00000008 | 0x00000080, "PobClaudeInput", "", 0x80000000, 0, 0, 10, 10, None, None, inst, None)
    # WS_CHILD | WS_VISIBLE | ES_AUTOHSCROLL
    edit = user32.CreateWindowExW(0, "EDIT", "", 0x40000000 | 0x10000000 | 0x0080, 0, 0, 10, 10, frame, None, inst, None)
    old_edit_proc = user32.SetWindowLongPtrW(edit, -4, ctypes.cast(edit_proc, ctypes.c_void_p))
    user32.SetTimer(frame, 1, 120, None)
    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))


def main() -> None:
    import threading
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # positions below are real pixels
    except Exception:
        pass
    agent, state = Agent(), {}
    pob_pid = int(sys.argv[1])
    worker = threading.Thread(target=agent.run, args=(pob_pid, state), daemon=True)
    worker.start()
    try:
        run_input_box(agent, state)
    except Exception as ex:  # no text box: the panel still works for English typing
        log(f"input box unavailable: {ex!r}")
    worker.join()


if __name__ == "__main__":
    main()
