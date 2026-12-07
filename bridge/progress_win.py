"""A small "please wait" window made with plain Windows calls.

The program is started from a desktop icon without a console, and the Python
that ships in the all-in-one download has no tkinter, so this uses ctypes only.

    run("title", "headline", "detail text", work)      work(set_detail) runs in a thread
    ask("title", "question")  -> True / False
"""
from __future__ import annotations

import ctypes
import threading
from ctypes import wintypes


def ask(title: str, text: str) -> bool:
    # MB_YESNO | MB_ICONQUESTION | MB_TOPMOST; IDYES == 6
    return ctypes.windll.user32.MessageBoxW(None, text, title, 0x04 | 0x20 | 0x40000) == 6


def tell(title: str, text: str, error: bool = False) -> None:
    ctypes.windll.user32.MessageBoxW(None, text, title, (0x10 if error else 0x40) | 0x40000)


def run(title: str, headline: str, detail: str, work) -> None:
    """Show the window while work(set_detail) runs; re-raises what work raised."""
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
    user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                       ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                       wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.SetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
    # handles are 64-bit: every call that takes one needs its types spelled out
    user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.UpdateWindow.argtypes = [wintypes.HWND]
    user32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, wintypes.LPVOID]
    user32.GetMessageW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.UINT]
    user32.TranslateMessage.argtypes = [ctypes.c_void_p]
    user32.DispatchMessageW.argtypes = [ctypes.c_void_p]
    gdi32.DeleteObject.argtypes = [wintypes.HANDLE]
    gdi32.CreateFontW.restype = wintypes.HANDLE
    gdi32.GetStockObject.restype = wintypes.HANDLE
    kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]

    state = {"detail": detail, "shown": detail, "error": None, "dots": 0}

    def set_detail(text: str) -> None:
        state["detail"] = text

    def job() -> None:
        try:
            work(set_detail)
        except BaseException as ex:  # handed back to the caller below
            state["error"] = ex

    worker = threading.Thread(target=job, daemon=True)

    @WNDPROC
    def proc(hwnd, msg, wp, lp):
        if msg == 0x0113:  # WM_TIMER
            if not worker.is_alive():
                user32.DestroyWindow(hwnd)
                return 0
            state["dots"] = (state["dots"] + 1) % 16
            if state["detail"] != state["shown"]:
                state["shown"] = state["detail"]
                user32.SetWindowTextW(body, state["shown"])
            user32.SetWindowTextW(head, headline + " " + "." * (state["dots"] // 4 + 1))
            return 0
        if msg == 0x0010:  # WM_CLOSE: closing the window would not stop the work
            return 0
        if msg == 0x0002:  # WM_DESTROY
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wp, lp)

    inst = kernel32.GetModuleHandleW(None)
    cls = WNDCLASS()
    cls.lpfnWndProc, cls.hInstance, cls.lpszClassName = proc, inst, "PobClaudeWait"
    cls.hbrBackground = gdi32.GetStockObject(0)  # white
    user32.RegisterClassW(ctypes.byref(cls))
    w, h = 520, 210
    x = (user32.GetSystemMetrics(0) - w) // 2
    y = (user32.GetSystemMetrics(1) - h) // 2
    # WS_CAPTION | WS_SYSMENU; WS_EX_TOPMOST
    frame = user32.CreateWindowExW(0x00000008, "PobClaudeWait", title, 0x00C00000 | 0x00080000, x, y, w, h, None, None, inst, None)
    # WS_CHILD | WS_VISIBLE | SS_CENTER
    head = user32.CreateWindowExW(0, "STATIC", headline, 0x50000001, 10, 26, w - 36, 34, frame, None, inst, None)
    body = user32.CreateWindowExW(0, "STATIC", detail, 0x50000001, 10, 74, w - 36, 80, frame, None, inst, None)
    big = gdi32.CreateFontW(-22, 0, 0, 0, 700, 0, 0, 0, 1, 0, 0, 5, 0, "Malgun Gothic")
    small = gdi32.CreateFontW(-16, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, "Malgun Gothic")
    user32.SendMessageW(head, 0x0030, big, 1)
    user32.SendMessageW(body, 0x0030, small, 1)
    user32.ShowWindow(frame, 5)
    user32.UpdateWindow(frame)
    worker.start()
    user32.SetTimer(frame, 1, 150, None)
    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(msg))
        user32.DispatchMessageW(ctypes.byref(msg))
    user32.UnregisterClassW("PobClaudeWait", inst)
    worker.join()
    if state["error"]:
        raise state["error"]
