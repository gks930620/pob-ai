"""Runs next to the Path of Building window and answers its own-AI panel.

When [트리 다듬기 시작] is pressed in the panel, this picks the request up through the bridge
socket and runs the tree search of 자체AI/탐색/search.lua on the build shown in the window,
one round at a time, writing each change into the panel. When the trained model
(자체AI/data/<league>/학습/model.pt) and PyTorch are on this PC, the model advises every round;
without them the search still works on Path of Building's own numbers.

Nothing leaves this PC: no account, no subscription, no internet.

Started by start_pob.py; exits when the PoB process is gone.
"""
from __future__ import annotations

import ctypes
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pob_engine import GuiEngine, LuaError  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OWN = ROOT / "자체AI"
SEARCH = OWN / "탐색" / "search.lua"
LOG = ROOT / "pob_gui.log"
GOALS = {"balance": (1.0, 1.0), "dps": (1.0, 0.3), "tank": (0.3, 1.0)}
GOAL_NAME = {"balance": "고르게", "dps": "피해 위주", "tank": "생존 위주"}
MAX_ROUNDS = 40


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


def big(n: float) -> str:
    """A number the way the game community writes it: 93.9만, 1.2억."""
    n = float(n or 0)
    if n >= 1e8:
        return f"{n / 1e8:.1f}억"
    if n >= 1e4:
        return f"{n / 1e4:.1f}만"
    return f"{n:,.0f}"


class Agent:
    def __init__(self) -> None:
        self._advisor: object = None  # None = not tried yet, False = not available

    def advisor(self):
        """The trained model, when this PC has one and can run it."""
        if self._advisor is None:
            self._advisor = False
            models = sorted(OWN.glob("data/*/학습/model.pt"), key=lambda p: p.stat().st_mtime, reverse=True)
            if models:
                try:
                    sys.path.insert(0, str(OWN / "학습"))
                    from advisor import Advisor
                    self._advisor = Advisor(models[0])
                    log(f"model loaded: {models[0]}")
                except Exception as ex:  # no PyTorch, or a model from an older version
                    log(f"model not used: {ex!r}")
        return self._advisor or None

    def say(self, g: GuiEngine, role: str, text: str) -> None:
        try:
            g.call("ai_push", role, text)
        except LuaError:
            pass

    def status(self, g: GuiEngine, busy: bool, text: str | None = None) -> None:
        try:
            g.call("ai_status", busy, text)
        except LuaError:
            pass

    def improve(self, g: GuiEngine, goal: str) -> None:
        w = GOALS.get(goal, GOALS["balance"])
        try:
            if not SEARCH.exists():
                self.say(g, "error", "자체 AI 파일(자체AI/탐색/search.lua)이 없습니다. 업데이트.bat을 실행해 주세요.")
                return
            r = g.call("ai_load", SEARCH.as_posix())
            if r.get("error"):
                self.say(g, "error", r["error"])
                return
            self.status(g, True, "학습한 모델을 불러오는 중")
            model = self.advisor()
            self.say(g, "info", f"목표: {GOAL_NAME.get(goal, goal)}\n"
                     + ("상위 유저 빌드로 학습한 모델이 후보를 골라 줍니다." if model
                        else "학습한 모델이 이 PC에 없어 PoB 계산만으로 찾습니다."))
            first = last = None
            changes = 0
            for n in range(1, MAX_ROUNDS + 1):
                if g.call("ai_poll").get("stop"):
                    self.say(g, "info", "멈췄습니다.")
                    break
                self.status(g, True, f"{n}번째 시도 (바뀐 곳 {changes}개)")
                if model:
                    try:
                        model.advise(g)
                    except Exception as ex:  # the search goes on without advice
                        log(f"advice failed: {ex!r}")
                        g.run("search.advise(nil, nil, nil)")
                        model = None
                else:
                    g.run("search.advise(nil, nil, nil)")
                r = g.call("ai_round", w[0], w[1])
                if r.get("error"):
                    self.say(g, "error", r["error"])
                    break
                if not r.get("improved"):
                    self.say(g, "info", "더 좋아지는 변경을 찾지 못했습니다." if changes else
                             "지금 트리에서 더 좋아지는 변경을 찾지 못했습니다.")
                    break
                changes += 1
                last = r
                first = first or r
                self.say(g, "step", f"{changes}. 뺌: {', '.join(r['removed']) or '작은 노드'}\n   찍음: {', '.join(r['added'])}\n"
                                    f"   점수 +{r['pobPct']:.1f}%  (피해 {big(r['dps'])}, 실질 생명력 {big(r['ehp'])})")
            if changes:
                self.say(g, "result", f"{changes}곳을 바꿨습니다. 지금 피해 {big(last['dps'])}, 실질 생명력 {big(last['ehp'])}.\n"
                                      "마음에 안 들면 트리 탭에서 Ctrl+Z로 한 단계씩 되돌리세요. 저장은 직접 하셔야 남습니다.")
        except LuaError as ex:
            log(f"search stopped: {ex}")
            self.say(g, "error", f"중간에 멈췄습니다: {ex}")
        finally:
            self.status(g, False)

    def run(self, pob_pid: int) -> None:
        log(f"own-AI agent started for PoB pid {pob_pid}")
        while pid_alive(pob_pid):
            time.sleep(0.3)
            if not pob_is_foreground():  # PoB only answers while it is the active window; do not wake it just to poll
                continue
            g = GuiEngine.connect()
            if not g:
                continue
            try:
                r = g.call("ai_poll")
            except LuaError:
                continue
            if r.get("request"):
                self.improve(g, r["request"])
        log("PoB closed; own-AI agent exiting")


if __name__ == "__main__":
    Agent().run(int(sys.argv[1]))
