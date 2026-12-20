"""Runs next to the Path of Building window and answers its own-AI panel.

When [트리 다듬기 시작] is pressed in the panel, this picks the request up through the bridge
socket and runs the tree search of 자체AI/탐색/search.lua on the build shown in the window,
one round at a time, writing each change into the panel. When the trained model
is there (자체AI/모델/model.json, or one trained on this PC), the model advises every round;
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
            try:
                sys.path.insert(0, str(OWN / "모델"))
                from lite import find
                found, where = find(OWN)
                self._advisor = found or False
                log(f"model loaded: {where}" if found else f"model not used: {where}")
            except Exception as ex:  # a release without the model folder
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

    def suggest(self, g: GuiEngine, goal: str, budget, unit) -> None:
        """Other unique items and support gems that raise the score, with the price asked on the trade site now."""
        try:
            if not SEARCH.exists() or not (OWN / "추천" / "recommend.py").exists():
                self.say(g, "error", "추천 파일(자체AI/추천)이 없습니다. 업데이트.bat을 실행해 주세요.")
                return
            r = g.call("ai_load", SEARCH.as_posix())
            if r.get("error"):
                self.say(g, "error", r["error"])
                return
            if g.run("return tostring(search.gear_options ~= nil)") != "true":
                self.say(g, "error", "PoB를 닫고 다시 실행해 주세요 (새 추천 기능을 읽어야 합니다).")
                return
            sys.path.insert(0, str(OWN / "추천"))
            import recommend
            self.status(g, True, "후보를 계산하는 중")
            r = recommend.suggest(g, GOALS.get(goal, GOALS["balance"]), budget, unit=unit or "chaos",
                                  say=lambda text: self.status(g, True, text),
                                  stop=lambda: bool(g.call("ai_poll").get("stop")))
            options = r.get("options") or []
            if r.get("error") and not options:
                self.say(g, "error", "점수를 낼 수 없습니다. 주 스킬과 장비가 있는지 확인하세요."
                         if r["error"] == "nothing to score" else r["error"])
                return
            if not options:
                self.say(g, "info", "점수가 오르는 후보를 찾지 못했습니다. 상위 유저들이 쓰는 것 중에서는 지금 장비와 젬이 이미 좋습니다.")
                return
            names = g.call("ai_names", sorted({x for o in options for x in (o["name"], o.get("was"), o.get("slot")) if x}))
            ko = lambda n: names.get(n, n) if isinstance(names, dict) else n
            rate = r.get("rate")
            head = f"목표: {GOAL_NAME.get(goal, goal)}"
            if budget is not None:
                head += f" · 예산 {budget:g} {'디바인' if unit == 'divine' else '카오스'}"
            if rate:
                head += f"\n지금 1 디바인 = 약 {rate:g} 카오스"
            self.say(g, "info", head)
            for n, o in enumerate(options, 1):
                what = (f"보조 젬: {ko(o['was'])} → {ko(o['name'])}" if o["kind"] == "gem"
                        else f"{ko(o['slot'])}: {ko(o['was']) if o.get('was') else '(빈 칸)'} → {ko(o['name'])}")
                p = o.get("price") or {}
                if "chaos" in p:
                    c = p["chaos"]
                    cost = f"{c / rate:.1f} 디바인 ({c:.0f} 카오스)" if rate and c >= rate else f"{c:g} 카오스"
                    price = f"지금 약 {cost} · 매물 {p.get('listed', 0)}개"
                    if o.get("affordable") is False:
                        price += " · 예산 초과"
                else:
                    price = f"가격 모름 ({p.get('error', '묻지 못함')})"
                extra = []
                if o.get("share") is not None:
                    extra.append(f"상위 유저 {o['share'] * 100:.0f}%가 사용")
                if (o.get("links") or 0) >= 6:
                    extra.append("6링크 매물 기준")
                if o["kind"] == "gem":
                    extra.append(f"레벨 {o['level']} 이상 기준")
                self.say(g, "step" if o.get("affordable") is not False else "info",
                         f"{n}. {what}\n   점수 {o['pobPct']:+.1f}%  (피해 {o['dpsPct']:+.1f}%, 생존 {o['ehpPct']:+.1f}%)\n   {price}"
                         + (f"\n   {' · '.join(extra)}" if extra else ""))
            tail = "빌드는 바꾸지 않았습니다. 마음에 드는 것은 PoB에서 직접 바꿔 보세요.\n가격은 싼 매물 다섯 개의 가운데 값이고, 부른 값이라 실제 거래가와 다를 수 있습니다. 고유 아이템의 수치는 중간값으로 계산했습니다."
            if r.get("note"):
                tail += "\n" + r["note"]
            if r.get("error"):
                tail += "\n" + r["error"]
            if not r.get("peers"):
                tail += "\n이 스킬을 쓰는 상위 유저 자료가 적어, 같은 전직과 전체 유저가 많이 쓰는 고유 아이템으로 찾았습니다."
            self.say(g, "result", tail)
        except LuaError as ex:
            log(f"suggestions stopped: {ex}")
            self.say(g, "error", f"중간에 멈췄습니다: {ex}")
        except Exception as ex:   # the trade site, a broken file: say it instead of leaving the panel waiting
            log(f"suggestions failed: {ex!r}")
            self.say(g, "error", f"추천하지 못했습니다: {str(ex)[:200]}")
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
            if r.get("request") and r.get("kind") == "suggest":
                self.suggest(g, r["request"], r.get("budget"), r.get("unit"))
            elif r.get("request"):
                self.improve(g, r["request"])
        log("PoB closed; own-AI agent exiting")


if __name__ == "__main__":
    Agent().run(int(sys.argv[1]))
