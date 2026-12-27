"""Runs next to the Path of Building window and answers its own-AI panel.

When [트리 다듬기 시작] is pressed in the panel, this picks the request up through the bridge
socket and runs the tree search of 자체AI/탐색/search.lua on the build shown in the window,
one round at a time, writing each change into the panel. When the trained model
is there (자체AI/모델/model.json, or one trained on this PC), the model advises every round;
without them the search still works on Path of Building's own numbers.

No account and no subscription. The tree search stays on this PC; only [장비·젬 추천] goes online,
to ask the official trade site for prices.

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
            # the tree is done: see whether an allocated mastery has a better effect (costs no points)
            if (OWN / "추천" / "recommend.py").exists() and g.run("return tostring(search.mastery_round ~= nil)") == "true":
                sys.path.insert(0, str(OWN / "추천"))
                import recommend
                for _ in range(8):
                    if g.call("ai_poll").get("stop"):
                        break
                    self.status(g, True, f"마스터리를 살펴보는 중 (바뀐 곳 {changes}개)")
                    m = recommend.mastery_round(g, w)
                    if not m.get("improved"):
                        break
                    g.run("build.buildFlag = true")
                    changes += 1
                    last = m
                    gone = (m.get("removed") or []) + ([m["removedNode"]] if m.get("new") and not m.get("removed") else [])
                    names = g.call("ai_names", [m["mastery"], m.get("was") or "", m["now"]] + gone)
                    ko = lambda n: names.get(n, n) if isinstance(names, dict) else n
                    if m.get("new"):   # a mastery the tree did not have, paid for with its least useful point
                        self.say(g, "step", f"{changes}. 새 마스터리 {ko(m['mastery'])}\n   뺌: {', '.join(ko(x) for x in gone)}\n   찍음: {ko(m['now'])}\n"
                                            f"   점수 +{m['pobPct']:.1f}%  (피해 {big(m['dps'])}, 실질 생명력 {big(m['ehp'])})")
                    else:
                        self.say(g, "step", f"{changes}. 마스터리 {ko(m['mastery'])}\n   전: {ko(m['was'])}\n   후: {ko(m['now'])}\n"
                                            f"   점수 +{m['pobPct']:.1f}%  (피해 {big(m['dps'])}, 실질 생명력 {big(m['ehp'])})")
            if changes:
                self.say(g, "result", f"{changes}곳을 바꿨습니다. 지금 피해 {big(last['dps'])}, 실질 생명력 {big(last['ehp'])}.\n"
                                      "마음에 안 들면 트리 탭에서 Ctrl+Z로 한 단계씩 되돌리세요. 저장은 직접 하셔야 남습니다.")
        except LuaError as ex:
            log(f"search stopped: {ex}")
            self.say(g, "error", f"중간에 멈췄습니다: {ex}")
        except Exception as ex:   # a broken file, an unexpected answer: say it and stay alive for the next request
            log(f"search failed: {ex!r}")
            self.say(g, "error", f"중간에 멈췄습니다: {str(ex)[:200]}")
        finally:
            self.status(g, False)

    def suggest(self, g: GuiEngine, goal: str, budget, unit, parts=None) -> None:
        """Other unique items and support gems that raise the score, with the price asked on the trade site now."""
        try:
            if not SEARCH.exists() or not (OWN / "추천" / "recommend.py").exists():
                self.say(g, "error", "추천 파일(자체AI/추천)이 없습니다. 업데이트.bat을 실행해 주세요.")
                return
            r = g.call("ai_load", SEARCH.as_posix())
            if r.get("error"):
                self.say(g, "error", r["error"])
                return
            if g.run("return tostring(search.rare_slots ~= nil)") != "true":
                self.say(g, "error", "PoB를 닫고 다시 실행해 주세요 (새 추천 기능을 읽어야 합니다).")
                return
            sys.path.insert(0, str(OWN / "추천"))
            import recommend
            self.status(g, True, "후보를 계산하는 중")
            r = recommend.suggest(g, GOALS.get(goal, GOALS["balance"]), budget, unit=unit or "chaos",
                                  parts=parts.split(",") if parts else None,
                                  say=lambda text: self.status(g, True, text),
                                  stop=lambda: bool(g.call("ai_poll").get("stop")))
            options = r.get("options") or []
            if r.get("error") and not options:
                self.say(g, "error", "점수를 낼 수 없습니다. 주 스킬과 장비가 있는지 확인하세요."
                         if r["error"] == "nothing to score" else r["error"])
                return
            wanted = {x for o in options for x in (o["name"], o.get("was"), o.get("slot")) if x}
            wanted |= {x for o in options for roll in o.get("rolls") or [] for x in (roll["want"], roll["best"])}
            wanted |= {n["slot"] for n in r.get("rareNotes") or []}
            wanted |= {x for n in list(r.get("rareNotes") or []) + options if n.get("hint") for x in (n["hint"]["was"], n["hint"]["now"])}
            fa = r.get("flaskAdvice") or {}
            wanted |= {x["line"] for x in fa.get("mods") or []} | {x["name"] for x in fa.get("kinds") or []} | ({fa["scope"]} if fa.get("scope") else set())
            names = g.call("ai_names", sorted(wanted))
            ko = lambda n: names.get(n, n) if isinstance(names, dict) else n
            rate = r.get("rate")
            cost = lambda c: f"{c / rate:.1f} 디바인 ({c:.0f} 카오스)" if rate and c >= rate else f"{c:g} 카오스"
            where = lambda o: o.get("slotLabel") or ko(o["slot"])
            title = lambda o: (f"보조 젬: {ko(o['was'])} → {ko(o['name'])}" if o["kind"] == "gem" else
                               f"{where(o)}{' (' + o.get('tag', '희귀') + ')' if o['kind'] == 'rare' else ''}: {ko(o['was']) if o.get('was') else '(빈 칸)'} → {ko(o['name'])}")
            head = f"목표: {GOAL_NAME.get(goal, goal)}"
            if budget is not None:
                head += f" · 예산 {budget:g} {'디바인' if unit == 'divine' else '카오스'}"
            if rate:
                head += f"\n지금 1 디바인 = 약 {rate:g} 카오스"
            head += "\n목록이 길면 이 창 위에서 마우스 휠로 내려 보세요."
            self.say(g, "info", head)
            b = r.get("bundle")
            if b:   # a set to buy together comes first
                lines = [f"{'예산 안에서 ' if budget is not None else ''}같이 사면 좋은 묶음: 점수 {b['pobPct']:+.1f}%  (피해 {b['dpsPct']:+.1f}%, 생존 {b['ehpPct']:+.1f}%)",
                         f"합계 약 {cost(b['cost'])}"]
                for i, st in enumerate(b["steps"], 1):
                    lines.append(f"   {i}) {title(options[st['index']])} · 여기까지 {st['totalPct']:+.1f}%")
                self.say(g, "result", "\n".join(lines))
            for n, o in enumerate(options, 1):
                p = o.get("price") or {}
                if "chaos" in p:
                    price = f"지금 약 {cost(p['chaos'])} · 매물 {p.get('listed', 0)}개"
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
                    if o.get("unseen"):
                        extra.append(f"주의: PoB는 {ko(o['was'])}의 효과를 계산하지 못합니다(빼도 점수가 그대로). 쓰는 이유가 있다면 바꾸지 마세요")
                if o.get("flask"):
                    extra.append(f"주의: {ko(o['was'])}의 옵션을 잃습니다. 이동 속도·상태 이상 면역처럼 계산에 안 잡히는 옵션이면 손해일 수 있습니다")
                text = (f"{n}. {title(o)}\n   점수 {o['pobPct']:+.1f}%  (피해 {o['dpsPct']:+.1f}%, 생존 {o['ehpPct']:+.1f}%)\n   {price}"
                        + (f"\n   {' · '.join(extra)}" if extra else ""))
                if o["kind"] == "item" and o.get("lowPct") is not None:
                    rolls = [x for x in o.get("rolls") or [] if x["spread"] >= 1]
                    if o["highPct"] - o["lowPct"] >= 0.2:
                        text += f"\n   수치에 따라 점수 {o['lowPct']:+.1f}% ~ {o['highPct']:+.1f}%"
                    if rolls:
                        text += "\n   살 때 볼 옵션: " + ", ".join(
                            f"{ko(x['want'])} {'이상' if x['higherIsBetter'] else '이하'} (최고 {ko(x['best'])})" for x in rolls)
                    if p.get("rolls"):
                        text += "\n   가격은 이 수치 이상인 매물 기준"
                if o["kind"] == "rare":
                    text += "\n   매물 옵션: " + " · ".join(o["mods"])
                    text += "\n   찾은 조건: " + ", ".join(x["show"] for x in o["need"])
                    if o.get("hint"):
                        text += f"\n   계산해 보니 주요 노드 {ko(o['hint']['was'])}을(를) {ko(o['hint']['now'])}(으)로 바꾸는 것이 가장 좋아서 그렇게 찾았습니다"
                self.say(g, "step" if o.get("affordable") is not False else "info", text)
            for note in r.get("rareNotes") or []:
                self.say(g, "info", f"{where(note)} ({note.get('tag', '희귀')}): " + ", ".join(x["show"] for x in note["need"])
                         + f" 조건으로 {note['listed']}개를 찾아 {len(note['tried'])}개를 계산했지만, 지금 것보다 좋은 매물이 없었습니다." + (f" 주요 노드 {ko(note['hint']['was'])}을(를) {ko(note['hint']['now'])}(으)로 바꾼 군 주얼이면 점수 {note['hint']['pobPct']:+.1f}%입니다." if note.get("hint") else ""))
            if not options:
                self.say(g, "info", "점수가 오르는 후보를 찾지 못했습니다. 지금 장비와 젬이 이미 좋습니다.")
            if fa:   # not a calculation: what other players carry in their flask slots
                who = f"{ko(fa['scope'])} 상위 유저" if fa.get("scope") else "상위 유저"
                lines = [f"플라스크 비교 ({who} {fa['n']}명이 쓰는 것 중 이 빌드에 없는 것)"]
                lines += [f"   {x['share'] * 100:.0f}%가 사용: {ko(x['name'])}" for x in fa["kinds"]]
                lines += [f"   {x['share'] * 100:.0f}%가 사용하는 옵션: {ko(x['line'])}" for x in fa["mods"]]
                lines.append("   PoB는 생명력 플라스크나 출혈 면역 같은 효과를 계산하지 못해서, 점수 대신 다른 유저와 비교한 것입니다. 수치는 예시입니다.")
                self.say(g, "info", "\n".join(lines))
            tail = "빌드는 바꾸지 않았습니다. 마음에 드는 것은 PoB에서 직접 바꿔 보세요.\n점수는 PoB 계산(피해 x 생존력)입니다. 가격은 싼 매물 다섯 개의 가운데 값(희귀 아이템은 그 매물의 값)이고, 부른 값이라 실제 거래가와 다를 수 있습니다."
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
                self.suggest(g, r["request"], r.get("budget"), r.get("unit"), r.get("parts"))
            elif r.get("request"):
                self.improve(g, r["request"])
        log("PoB closed; own-AI agent exiting")


if __name__ == "__main__":
    Agent().run(int(sys.argv[1]))
