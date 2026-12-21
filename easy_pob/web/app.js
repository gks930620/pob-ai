"use strict";
// Easy PoB page. Everything shown comes from the PoB engine behind /api; nothing is calculated here.
const $ = id => document.getElementById(id);
const el = (tag, cls, text) => { const e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; };
let S = null;            // the build as the engine reports it
let classes = [];
let tree = null;         // node positions, fetched once per tree version
let selSlot = null;
let busy = 0;

async function call(fn, args = [], state = true) {
  busy++;
  document.body.style.cursor = "progress";
  try {
    const r = await fetch("/api", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ fn, args, state }) });
    const j = await r.json();
    if (!j.ok) { toast(j.error); throw new Error(j.error); }
    if (j.state) { S = j.state; render(); }
    return j.result;
  } finally {
    if (--busy === 0) document.body.style.cursor = "";
  }
}

function toast(text, ok) {
  const t = $("toast");
  t.textContent = text; t.className = ok ? "ok" : "";
  clearTimeout(toast.timer); toast.timer = setTimeout(() => t.className = "hidden", ok ? 2200 : 5000);
}

// 12345678 -> "1,234.6만"; small numbers stay as they are
function big(v) {
  if (v == null) return "-";
  const a = Math.abs(v);
  if (a >= 1e8) return (v / 1e8).toLocaleString("ko-KR", { maximumFractionDigits: 2 }) + "억";
  if (a >= 1e4) return (v / 1e4).toLocaleString("ko-KR", { maximumFractionDigits: 1 }) + "만";
  return Math.round(v).toLocaleString("ko-KR");
}
let ICONS = {};
fetch("icons.json").then(r => r.ok ? r.json() : {}).then(j => { ICONS = j; if (S) render(); }).catch(() => {});
function itemIcon(item) {
  if (!item) return null;
  return (item.titleEn && ICONS["u:" + item.titleEn.replace("Foulborn ", "")]) || ICONS["b:" + item.baseEn] || null;
}
function img(src, cls) { const i = el("img", cls); i.src = src; i.loading = "lazy"; i.referrerPolicy = "no-referrer"; i.onerror = () => i.remove(); return i; }
const n0 = v => v == null ? "-" : Math.round(v).toLocaleString("ko-KR");

// ---------------------------------------------------------------- start
async function boot() {
  for (;;) {
    try {
      const s = await (await fetch("/api/status")).json();
      if (s.error) { $("loadingText").textContent = "엔진을 열지 못했습니다: " + s.error; return; }
      if (s.ready) break;
      if (s.note) $("loadingText").textContent = s.note;
    } catch (e) { /* server still starting */ }
    await new Promise(r => setTimeout(r, 700));
  }
  $("loading").classList.add("hidden");
  showHome();
}

async function showHome() {
  $("app").classList.add("hidden");
  $("home").classList.remove("hidden");
  const r = await call("builds", [], false);
  classes = r.classes || classes;
  fillClassSelects($("newClass"), $("newAsc"));
  const q = $("homeSearch").value.trim().toLowerCase();
  const fill = (box, list, mine) => {
    box.replaceChildren();
    const shown = list.filter(b => !b.name.startsWith("~~") && (!q || b.name.toLowerCase().includes(q)));
    if (!shown.length) box.append(el("div", "empty", mine ? "아직 없습니다. 위에서 새로 만들거나 코드를 넣어 시작하세요." : "없습니다."));
    for (const b of shown) {
      const row = el("div", "item");
      row.append(el("span", "grow", b.name), el("span", "dim", new Date(b.time * 1000).toLocaleDateString("ko-KR")));
      if (mine) {
        const del = el("button", "small danger", "지우기");
        del.onclick = async ev => { ev.stopPropagation(); if (confirm(`'${b.name}'을(를) 지울까요? ('지운 빌드' 폴더로 옮깁니다)`)) { await call("delete", [b.path], false); showHome(); } };
        row.append(del);
      }
      row.onclick = () => openBuild(() => call("open", [b.path], false));
      box.append(row);
    }
  };
  fill($("listMine"), r.mine, true);
  fill($("listPob"), r.pob, false);
}

function fillClassSelects(selC, selA, cur, curAsc) {
  selC.replaceChildren(...classes.map(c => new Option(c.ko, c.name)));
  if (cur) selC.value = cur;
  const asc = () => {
    const c = classes.find(c => c.name === selC.value) || classes[0];
    selA.replaceChildren(new Option("없음", "None"), ...(c ? c.ascendancies.map(a => new Option(a.ko, a.name)) : []));
  };
  asc();
  if (curAsc) selA.value = curAsc;
  selC.onchange = () => { asc(); if (selC.onpick) selC.onpick(); };
}

async function openBuild(loader) {
  S = await loader();
  $("home").classList.add("hidden");
  $("app").classList.remove("hidden");
  selSlot = null;
  tree = null;
  render();
  await loadTree();
  fitTree();
}

// ---------------------------------------------------------------- whole screen
function render() {
  if (!S) return;
  const i = S.info;
  if (document.activeElement !== $("buildName")) $("buildName").value = i.name;
  fillClassSelects($("selClass"), $("selAsc"), i.class, i.ascendancy);
  $("selClass").onpick = () => call("set_class", [$("selClass").value, null]).then(loadTree);
  $("selAsc").onchange = () => call("set_class", [null, $("selAsc").value === "None" ? "None" : $("selAsc").value]).then(loadTree);
  if (document.activeElement !== $("level")) $("level").value = i.level;
  $("autoLevel").checked = i.autoLevel;
  $("points").textContent = `패시브 ${i.points} / ${i.pointsMax}`;
  $("points").classList.toggle("bad", i.points > i.pointsMax);
  $("ascPoints").textContent = `전직 ${i.ascPoints} / ${i.ascPointsMax}`;
  $("ascPoints").classList.toggle("bad", i.ascPoints > i.ascPointsMax);
  renderSide();
  renderGear();
  if (selSlot) renderSlotPanel();
  drawTree();
}

function statRow(box, name, value, cls) {
  const r = el("div", "stat");
  r.append(el("span", "dim", name), el("b", cls, value));
  box.append(r);
}

function renderSide() {
  const s = S.stats, side = $("side");
  side.replaceChildren();
  if (S.warnings.length) {
    const w = el("div", "box warn");
    w.append(Object.assign(el("h4"), { textContent: "먼저 고칠 것" }));
    for (const t of S.warnings) w.append(el("div", null, "· " + t));
    side.append(w);
  }
  // main skill
  const b = el("div", "box");
  b.append(Object.assign(el("h4"), { textContent: "주 스킬" }));
  const sel = el("select"); sel.id = "mainSkill";
  for (const g of S.groups) {
    for (const sk of g.skills) {
      const o = new Option(sk.name + (g.slot ? ` (${slotLabel(g.slot)})` : ""), g.index + ":" + sk.index);
      if (g.main && sk.index === g.mainActive) o.selected = true;
      sel.append(o);
    }
  }
  if (!sel.options.length) sel.append(new Option("스킬 젬이 없습니다", ""));
  sel.onchange = () => { const [g, a] = sel.value.split(":").map(Number); call("set_main_skill", [{ group: g, activeSkill: a }]); };
  b.append(sel, el("div", "dps", big(s.dps)));
  statRow(b, s.minion ? "소환수 초당 피해" : "초당 피해 (DPS)", big(s.dps));
  if (s.fullDps > 0 && Math.abs(s.fullDps - s.dps) > 1) statRow(b, "전체 DPS", big(s.fullDps));
  if (s.dot > 0) statRow(b, "지속 피해", big(s.dot));
  if (s.speed) statRow(b, "초당 사용 횟수", s.speed.toFixed(2));
  if (s.crit) statRow(b, "치명타 확률", s.crit.toFixed(1) + "%");
  if (s.crit && s.critMulti) statRow(b, "치명타 배율", Math.round(s.critMulti * 100) + "%");
  if (s.hitChance && s.hitChance < 100) statRow(b, "명중 확률", Math.round(s.hitChance) + "%", s.hitChance < 90 ? "down" : null);
  side.append(b);

  const c = el("div", "box");
  c.append(Object.assign(el("h4"), { textContent: "캐릭터" }));
  const need = (have, req) => have < req ? "down" : null;
  statRow(c, "힘 / 민첩 / 지능", `${s.str} / ${s.dex} / ${s.int}`, need(s.str, s.reqStr) || need(s.dex, s.reqDex) || need(s.int, s.reqInt));
  statRow(c, "이동 속도", (s.moveSpeed >= 0 ? "+" : "") + Math.round(s.moveSpeed) + "%");
  statRow(c, "충전 최대 (권능/격분/인내)", `${s.charges.power ?? 0} / ${s.charges.frenzy ?? 0} / ${s.charges.endurance ?? 0}`);
  side.append(c);

  const d = el("div", "box");
  d.append(Object.assign(el("h4"), { textContent: "방어" }));
  statRow(d, "생명력", n0(s.life) + (s.lifeUnreserved != null && s.lifeUnreserved < s.life ? ` (사용 가능 ${n0(s.lifeUnreserved)})` : ""));
  if (s.es > 0) statRow(d, "에너지 보호막", n0(s.es));
  statRow(d, "마나", n0(s.mana) + (s.manaUnreserved != null ? ` (남음 ${n0(s.manaUnreserved)})` : ""), s.manaUnreserved < 0 ? "down" : null);
  if (s.ward > 0) statRow(d, "수호", n0(s.ward));
  statRow(d, "방어도", n0(s.armour));
  statRow(d, "회피", n0(s.evasion) + (s.evadeChance ? ` (${Math.round(s.evadeChance)}%)` : ""));
  statRow(d, "막기 / 주문 막기", `${Math.round(s.block || 0)}% / ${Math.round(s.spellBlock || 0)}%`);
  if (s.suppress) statRow(d, "주문 피해 억제", Math.round(s.suppress) + "%");
  const rr = el("div", "chips"); rr.append(el("span", "dim", "저항"));
  const rs = el("div", "resrow");
  for (const [k, cap] of [["fire", 75], ["cold", 75], ["lightning", 75], ["chaos", 0]]) {
    const v = s.res[k] ?? 0;
    const chip = el("span", "res " + k + (v < cap ? " low" : ""), v + "%");
    chip.title = { fire: "화염", cold: "냉기", lightning: "번개", chaos: "카오스" }[k] + " 저항" + (s.over[k] ? ` (초과 ${s.over[k]}%)` : "");
    rs.append(chip);
  }
  rr.append(rs); d.append(rr);
  statRow(d, "실질 생명력 (EHP)", big(s.ehp));
  const mh = el("div", "chips"); mh.append(el("span", "dim", "한 방에 버티는 피해 (물리·화염·냉기·번개·카오스)"));
  const ms = el("div", "resrow");
  for (const k of ["phys", "fire", "cold", "lightning", "chaos"]) {
    const chip = el("span", "res " + k, big(s.maxHit[k]));
    chip.title = { phys: "물리", fire: "화염", cold: "냉기", lightning: "번개", chaos: "카오스" }[k] + " 피해를 한 번에 이만큼까지 버팁니다";
    ms.append(chip);
  }
  mh.append(ms); d.append(mh);
  side.append(d);

  const r = el("div", "box");
  r.append(Object.assign(el("h4"), { textContent: "회복" }));
  statRow(r, "생명력 재생 (초당)", s.lifeRegen ? n0(s.lifeRegen) : "-");
  statRow(r, "생명력 흡수 (초당)", s.lifeLeech ? n0(s.lifeLeech) : "-");
  if (s.es > 0) statRow(r, "보호막 재충전 (초당)", s.esRecharge ? n0(s.esRecharge) : "-");
  statRow(r, "마나 재생 (초당)", s.manaRegen ? n0(s.manaRegen) : "-");
  side.append(r);
}

const AREA = { "Weapon 1": "w1", "Weapon 2": "w2", Helmet: "he", Amulet: "am", "Body Armour": "bo", "Ring 1": "r1", "Ring 2": "r2", Gloves: "gl", Boots: "bt", Belt: "be" };
function slotLabel(name) { const s = S.slots.find(x => x.slot === name); return s ? s.label : name; }

function gemChips(slotName) {
  const box = el("div", "gems");
  for (const g of S.groups.filter(g => g.slot === slotName)) {
    for (const gem of g.gems) {
      const c = el("span", `gem ${gem.color}${gem.support ? " sup" : ""}${gem.enabled && g.enabled ? "" : " off"}${g.main && !gem.support ? " mainG" : ""}`, gem.name);
      c.title = `${gem.name} · 레벨 ${gem.level}${gem.quality ? " · 퀄리티 " + gem.quality : ""}`;
      box.append(c);
    }
  }
  return box;
}

function slotCard(s) {
  const d = el("div", "slot" + (selSlot === s.slot ? " sel" : ""));
  const lab = el("div", "lab"); lab.append(el("span", null, s.label || "주얼"));
  if (s.item && s.item.sockets.length) lab.append(el("span", null, "홈 " + s.item.sockets.length));
  d.append(lab);
  if (s.item) {
    const row = el("div", "itrow"), txt = el("div");
    const ic = itemIcon(s.item);
    if (ic) row.append(img(ic, "iticon"));
    txt.append(el("div", "nm " + s.item.rarity, s.item.name));
    if (s.item.base) txt.append(el("div", "bs", s.item.base));
    row.append(txt); d.append(row);
  } else d.append(el("div", "dim", "비어 있음"));
  d.append(gemChips(s.slot));
  d.onclick = () => { selSlot = s.slot; showTab("slot"); render(); };
  return d;
}

function renderGear() {
  const g = $("gear");
  const top = g.scrollTop;
  g.replaceChildren();
  const doll = el("div", "doll");
  for (const s of S.slots.filter(s => AREA[s.slot])) {
    const c = slotCard(s); c.style.gridArea = AREA[s.slot]; doll.append(c);
  }
  g.append(doll);
  g.append(el("div", "sectionTitle", "플라스크 (켜 둔 것만 계산에 들어갑니다)"));
  const fl = el("div", "flasks");
  for (const s of S.slots.filter(s => s.slot.startsWith("Flask"))) {
    const c = slotCard(s);
    if (s.active) c.classList.add("on");
    if (s.item) {
      const t = el("label", "dim"); const cb = el("input"); cb.type = "checkbox"; cb.checked = !!s.active;
      cb.onclick = ev => { ev.stopPropagation(); call("easy_set_flask", [s.slot, cb.checked]); };
      t.onclick = ev => ev.stopPropagation();
      t.append(cb, " 사용 중"); c.append(t);
    }
    fl.append(c);
  }
  g.append(fl);
  if (S.jewels.length) {
    g.append(el("div", "sectionTitle", "주얼 (트리에서 주얼 홈을 찍으면 칸이 생깁니다)"));
    const jw = el("div", "jewels");
    for (const j of S.jewels) {
      const c = slotCard({ slot: j.slot, label: j.allocated ? "주얼 홈" : "주얼 (홈을 안 찍어 효과 없음)", item: j.item });
      jw.append(c);
    }
    g.append(jw);
  }
  const loose = S.groups.filter(x => !x.slot || !S.slots.some(s => s.slot === x.slot));
  g.append(el("div", "sectionTitle", "칸을 정하지 않은 젬 묶음"));
  const lb = el("div", "jewels");
  for (const grp of loose) {
    const c = el("div", "slot" + (selSlot === "group:" + grp.index ? " sel" : ""));
    c.append(Object.assign(el("div", "lab"), { textContent: grp.source ? "아이템이 주는 스킬 · " + grp.source : (grp.label || "젬 묶음 " + grp.index) }));
    const box = el("div", "gems");
    for (const gem of grp.gems) box.append(el("span", `gem ${gem.color}${gem.support ? " sup" : ""}${gem.enabled && grp.enabled ? "" : " off"}`, gem.name));
    c.append(box);
    c.onclick = () => { selSlot = "group:" + grp.index; showTab("slot"); render(); };
    lb.append(c);
  }
  const add = el("button", null, "+ 새 젬 묶음");
  add.onclick = async () => { const r = await call("add_group", [{ gems: [] }]); selSlot = "group:" + r.index; showTab("slot"); render(); };
  lb.append(add);
  g.append(lb);
  g.scrollTop = top;
}

// ---------------------------------------------------------------- the chosen slot
function showTab(name) {
  for (const b of document.querySelectorAll(".tabs button[data-tab]")) b.classList.toggle("on", b.dataset.tab === name);
  $("treeWrap").classList.toggle("hidden", name !== "tree");
  $("slotPanel").classList.toggle("hidden", name !== "slot");
  $("treeSearch").classList.toggle("hidden", name !== "tree");
  $("btnFit").classList.toggle("hidden", name !== "tree");
  if (name === "tree") { sizeTree(); drawTree(); } else renderSlotPanel();
}

function searchBox(placeholder, find, pick, onFocus) {
  const wrap = el("div");
  const inp = el("input"); inp.placeholder = placeholder; inp.style.width = "100%";
  const res = el("div", "results hidden");
  let timer;
  inp.oninput = () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const list = await find(inp.value.trim());
      res.replaceChildren();
      res.classList.remove("hidden");
      if (!list.length) res.append(el("div", "dim", "찾는 것이 없습니다"));
      for (const it of list) { const d = el("div", it.cls, it.text); d.onclick = () => pick(it); res.append(d); }
    }, 250);
  };
  if (onFocus) inp.onfocus = () => { if (!inp.value) inp.oninput(); };
  wrap.append(inp, res);
  return wrap;
}

function groupEditor(grp) {
  const box = el("div", "itemCard");
  const head = el("div", "row");
  head.append(el("b", null, grp.label || (grp.source ? "아이템이 주는 스킬" : "젬 묶음 " + grp.index)));
  if (grp.main) head.append(el("span", "pill", "주 스킬"));
  head.append(el("span", "grow"));
  const on = el("label", "dim"); const cb = el("input"); cb.type = "checkbox"; cb.checked = grp.enabled;
  cb.onchange = () => call("set_group", [grp.index, { enabled: cb.checked }]);
  on.append(cb, " 사용"); head.append(on);
  if (!grp.source) {
    const del = el("button", "small danger", "묶음 지우기");
    del.onclick = () => { if (confirm("이 젬 묶음을 지울까요?")) { call("remove_group", [grp.index]); if (selSlot.startsWith("group:")) selSlot = null; } };
    head.append(del);
  }
  box.append(head);
  grp.gems.forEach((gem, gi) => {
    const row = el("div", "gemRow");
    const en = el("input"); en.type = "checkbox"; en.checked = gem.enabled; en.title = "이 젬 사용";
    en.onchange = () => call("set_gem", [grp.index, gi + 1, { enabled: en.checked }]);
    const nm = el("span", `gname gem ${gem.color}${gem.support ? " sup" : ""}`, (gem.support ? "보조 · " : "") + gem.name);
    const gi2 = ICONS["g:" + gem.en.replace(" Support", "")];
    if (gi2) row.append(img(gi2, "gemicon"));
    const lv = el("input"); lv.type = "number"; lv.min = 1; lv.max = 40; lv.value = gem.level; lv.title = "레벨";
    lv.onchange = () => call("set_gem", [grp.index, gi + 1, { level: Number(lv.value) }]);
    const q = el("input"); q.type = "number"; q.min = 0; q.max = 30; q.value = gem.quality; q.title = "퀄리티";
    q.onchange = () => call("set_gem", [grp.index, gi + 1, { quality: Number(q.value) }]);
    const x = el("button", "small danger", "✕"); x.title = "젬 빼기";
    x.onclick = () => call("remove_gem", [grp.index, gi + 1]);
    row.prepend(en); row.append(nm, el("span", "dim", "레벨"), lv, el("span", "dim", "퀄"), q, x);
    box.append(row);
  });
  if (!grp.source) {
    box.append(searchBox("+ 젬 추가 (한글·영어 이름)", async q => {
      if (!q) return [];
      const r = await call("easy_find_gems", [q], false);
      return r.gems.map(g => ({ text: (g.support ? "보조 · " : "") + g.name, cls: "gem " + g.color, en: g.en }));
    }, it => call("add_gem", [grp.index, it.en])));
  }
  return box;
}

function renderSlotPanel() {
  const p = $("slotPanel");
  p.replaceChildren();
  if (!selSlot) { p.append(el("p", "dim", "왼쪽에서 장비 칸이나 젬 묶음을 누르면 여기서 고칩니다.")); return; }
  if (selSlot.startsWith("group:")) {
    const grp = S.groups.find(g => g.index === Number(selSlot.slice(6)));
    if (grp) p.append(groupEditor(grp)); else p.append(el("p", "dim", "없어진 묶음입니다."));
    return;
  }
  const s = S.slots.find(x => x.slot === selSlot) || (S.jewels.find(j => j.slot === selSlot) && { ...S.jewels.find(j => j.slot === selSlot), label: "주얼 홈" });
  if (!s) return;
  p.append(el("h3", null, s.label));
  const card = el("div", "itemCard");
  if (s.item) {
    const ic = itemIcon(s.item);
    if (ic) card.append(img(ic, "bigicon"));
    card.append(el("div", "nm " + s.item.rarity, s.item.name));
    if (s.item.base) card.append(el("div", "dim", s.item.base));
    let last = null;
    for (const l of s.item.lines) {
      const kind = (l.k === "implicit" || l.k === "enchant") ? "top" : "body";
      if (last && last !== kind) card.append(el("div", "sep"));
      card.append(el("div", "ln " + l.k, l.t + (l.k === "crafted" ? "  (제작)" : l.k === "fractured" ? "  (분열)" : "")));
      last = kind;
    }
    const row = el("div", "row"); row.style.marginTop = "8px";
    const off = el("button", "danger", "벗기기");
    off.onclick = () => call("unequip", [s.slot]).then(loadTree);
    row.append(off);
    if (s.item.rarity === "UNIQUE" && s.item.titleEn) {
      const pr = el("button", null, "한국 거래소 시세 보기"), out = el("span", "dim");
      pr.onclick = async () => {
        out.textContent = "거래소에 묻는 중… (몇 초 걸립니다)";
        try {
          const r = await call("price", [s.item.titleEn], false);
          const list = (r.cheapest || []).filter(p => p.price).slice(0, 5).map(p => `${p.price} ${({ chaos: "카오스", divine: "디바인" })[p.currency] || p.currency}`);
          out.textContent = list.length ? `매물 ${r.listed}개 · 싼 순서: ${list.join(", ")} (부른 값이라 실제 거래가와 다를 수 있음)` : `매물이 없습니다 (${r.listed || 0}개)`;
        } catch (e) { out.textContent = "시세를 가져오지 못했습니다."; }
      };
      row.append(pr, out);
    }
    card.append(row);
  } else card.append(el("div", "dim", "비어 있습니다."));
  p.append(card);

  const put = el("div", "itemCard");
  put.append(el("b", null, "아이템 넣기"));
  put.append(searchBox("고유 아이템 찾기 (한글·영어 이름)", async q => {
    if (!q) return [];
    const r = await call("easy_find_uniques", [q, s.slot], false);
    return r.items.map(i => ({ text: `${i.name} · ${i.base}`, cls: "UNIQUE", raw: i.text }));
  }, it => call("equip_item", [it.raw, s.slot]).then(loadTree)));
  const ta = el("textarea"); ta.rows = 4; ta.style.marginTop = "8px";
  ta.placeholder = "게임에서 아이템 위에 마우스를 올리고 Ctrl+C 한 글을 여기에 붙여 넣으세요 (영어 클라이언트 글)";
  const eq = el("button", null, "붙여 넣은 아이템 끼기");
  eq.onclick = () => { if (ta.value.trim()) call("equip_item", [ta.value, s.slot]).then(loadTree); };
  put.append(ta, eq);
  p.append(put);
  p.append(rareEditor(s));

  if (!s.slot.startsWith("Flask") && AREA[s.slot]) {
    p.append(el("h3", null, "이 칸의 젬"));
    const mine = S.groups.filter(g => g.slot === s.slot);
    for (const g of mine) p.append(groupEditor(g));
    const add = el("button", null, "+ 이 칸에 젬 묶음 추가");
    add.onclick = () => call("add_group", [{ slot: s.slot, gems: [] }]);
    p.append(add);
  }
}

// A rare item made from a list: pick the kind (base), then modifiers; each is added at its best roll.
const rareDraft = {};
function rareEditor(s) {
  const d = rareDraft[s.slot] || (rareDraft[s.slot] = { base: null, lines: [] });
  const box = el("div", "itemCard");
  box.append(el("b", null, "희귀 아이템 만들기"), el("div", "dim", "종류를 고르고 옵션을 골라 담으면 가장 좋은 수치로 들어갑니다. 수치는 담은 뒤 고칠 수 있습니다."));
  if (s.item && s.item.rarity !== "UNIQUE" && s.item.baseEn) {
    const cp = el("button", "small", "지금 낀 아이템에서 시작");
    cp.onclick = () => { d.base = { en: s.item.baseEn, name: s.item.base || s.item.name }; d.lines = s.item.lines.filter(l => l.k !== "implicit" && l.k !== "enchant").map(l => ({ en: l.e, name: l.t })); renderSlotPanel(); };
    box.append(cp);
  }
  const baseRow = el("div", "row"); baseRow.style.margin = "6px 0";
  baseRow.append(el("span", "dim", "종류:"), el("b", d.base ? "RARE" : "dim", d.base ? d.base.name : "아직 안 골랐습니다"));
  box.append(baseRow);
  box.append(searchBox("종류 찾기 (예: 판금, 반지 · 비워 두고 띄어쓰기 한 번 하면 전체)", async q => {
    const r = await call("easy_find_bases", [q, s.slot], false);
    return r.bases.map(b => ({ text: `${b.name} · ${b.type} · 요구 레벨 ${b.level}`, cls: "RARE", en: b.en, name: b.name }));
  }, it => { d.base = { en: it.en, name: it.name }; renderSlotPanel(); }, true));
  if (d.base) {
    d.lines.forEach((l, i) => {
      const row = el("div", "gemRow");
      const inp = el("input"); inp.value = l.en; inp.className = "grow"; inp.title = l.name + " (영어 원문 · 숫자를 고칠 수 있습니다)";
      inp.onchange = () => l.en = inp.value;
      const x = el("button", "small danger", "✕"); x.onclick = () => { d.lines.splice(i, 1); renderSlotPanel(); };
      row.append(el("span", "gname ln explicit", l.name), inp, x);
      box.append(row);
    });
    box.append(searchBox("+ 옵션 담기 (예: 생명력, 저항, 치명타)", async q => {
      if (!q) return [];
      const r = await call("easy_find_mods", [q, d.base.en], false);
      return r.mods.map(m => ({ text: `${m.name}  (${m.kind})`, cls: "ln explicit", en: m.en, name: m.name }));
    }, it => { d.lines.push({ en: it.en, name: it.name }); renderSlotPanel(); }));
    const mk = el("button", "primary", "만들어서 끼기"); mk.style.marginTop = "8px";
    mk.onclick = () => call("easy_make_rare", [s.slot, d.base.en, d.lines.map(l => l.en), ""]).then(loadTree);
    box.append(mk);
  }
  return box;
}

// ---------------------------------------------------------------- own AI
async function openAi() {
  const info = await call("ai_info", [], false);
  const box = $("modalBox");
  box.replaceChildren();
  const head = el("div", "mhead");
  const close = el("button", null, "닫기 ✕");
  head.append(el("b", null, "자체 AI · 패시브 트리 다듬기"), el("span", "grow"), close);
  const body = el("div", "mbody");
  if (!info.search) { body.append(el("p", null, "이 폴더에 자체 AI(자체AI/탐색)가 없습니다.")); box.append(head, body); close.onclick = closeModal; $("modal").classList.remove("hidden"); return; }
  body.append(el("p", null, "덜 중요한 노드를 빼고, 그 포인트를 PoB 점수가 가장 많이 오르는 곳에 다시 찍어 봅니다. 그다음 찍혀 있는 마스터리의 효과도 더 좋은 것이 있으면 바꿉니다. 점수가 오를 때만 바꿉니다. 장비·젬·포인트 수는 그대로입니다."),
    el("p", "dim", info.model ? "상위 유저 빌드로 학습한 모델이 같이 조언합니다." : "학습한 모델이 이 PC에 없어, PoB 계산만으로 찾습니다."));
  const row = el("div", "row");
  const goal = el("select");
  goal.append(new Option("피해와 생존을 고르게", "balance"), new Option("피해 위주", "dps"), new Option("생존 위주", "tank"));
  const go = el("button", "primary", "시작"), stop = el("button", null, "멈추기"); stop.disabled = true;
  row.append(el("span", "dim", "목표"), goal, go, stop);
  const log = el("div", "ailog");
  body.append(row, log);
  box.append(head, body);
  $("modal").classList.remove("hidden");
  let running = false, halt = false;
  close.onclick = () => { halt = true; closeModal(); };
  stop.onclick = () => { halt = true; stop.disabled = true; };
  go.onclick = async () => {
    if (running) return;
    running = true; halt = false; go.disabled = true; stop.disabled = false; log.replaceChildren();
    const d0 = S.stats.dps, e0 = S.stats.ehp;
    let changed = 0;
    try {
      for (let n = 1; n <= 20 && !halt; n++) {
        const line = el("div", "dim", `${n}번째: 찾는 중…`); log.append(line); log.scrollTop = 1e9;
        const r = await call("ai_round", [goal.value]);
        if (!r.improved) { line.textContent = `${n}번째: 더 나은 바꿈을 찾지 못해 멈췄습니다.`; break; }
        changed++;
        line.className = "";
        line.textContent = r.newMastery ? `${n}번째: 새 마스터리 ${r.mastery} · ${r.removed.join(", ")} 빼고 → ${r.added.join(", ")}`
          : r.mastery ? `${n}번째: 마스터리 ${r.mastery} · ${r.removed.join(", ")} → ${r.added.join(", ")}`
          : `${n}번째: ${r.removed.join(", ") || "일반 노드"} (${r.points}포인트) 빼고 → ${r.added.join(", ")}`;
        line.append(el("span", "up", `  점수 +${(r.pobPct ?? r.gainPct).toFixed(1)}%`));
      }
      const pct = (a, b) => a > 0 ? `${((b / a - 1) * 100 >= 0 ? "+" : "")}${((b / a - 1) * 100).toFixed(1)}%` : "-";
      log.append(el("div", "aisum", changed ? `결과: 피해 ${big(d0)} → ${big(S.stats.dps)} (${pct(d0, S.stats.dps)}), 실질 생명력 ${big(e0)} → ${big(S.stats.ehp)} (${pct(e0, S.stats.ehp)}). 마음에 안 들면 위의 ↶ 로 한 단계씩 되돌릴 수 있습니다.` : "바꾼 것이 없습니다. 지금 트리가 이 기준에서는 이미 좋습니다."));
    } catch (e) { log.append(el("div", "down", "멈췄습니다: " + e.message)); }
    running = false; go.disabled = false; stop.disabled = true; log.scrollTop = 1e9;
  };
}

// ---------------------------------------------------------------- suggestions with prices
async function openSuggest() {
  const box = $("modalBox");
  box.replaceChildren();
  const head = el("div", "mhead");
  const close = el("button", null, "닫기 ✕"); close.onclick = closeModal;
  head.append(el("b", null, "자체 AI · 장비·젬 추천"), el("span", "grow"), close);
  const body = el("div", "mbody");
  body.append(el("p", null, "이 스킬을 쓰는 상위 유저들이 많이 쓰는 고유 아이템과 보조 젬을 하나씩 넣어 보고, PoB 점수가 오르는 것만 추립니다. 가격은 저장해 둔 값이 아니라 지금 한국 거래소에 물어본 값입니다."),
    el("p", "dim", "고유 아이템은 어느 수치 이상을 사야 하는지, 희귀 아이템은 어떤 옵션 조건으로 찾았는지도 알려 줍니다. 거래소가 허용하는 속도에 맞춰 묻기 때문에 전부 찾으면 5~7분 걸립니다. 찾을 것을 줄이면 더 빨리 끝납니다. 바꾸기를 눌러야 빌드가 바뀝니다."));
  // what to look for: every part costs questions to the trade site
  const PARTS = [["unique", "고유 아이템·보조 젬"], ["gear", "희귀 방어구·장신구"], ["weapon", "희귀 무기·보조 장비"], ["jewel", "주얼"], ["cluster", "군 주얼"], ["flask", "플라스크"]];
  const partRow = el("div", "row");
  partRow.append(el("span", "dim", "찾을 것"));
  const partBox = {};
  for (const [id, name] of PARTS) {
    const lab = el("label", "part"); const c = el("input"); c.type = "checkbox"; c.checked = true; partBox[id] = c;
    lab.append(c, " " + name); partRow.append(lab);
  }
  const row = el("div", "row");
  const goal = el("select");
  goal.append(new Option("피해와 생존을 고르게", "balance"), new Option("피해 위주", "dps"), new Option("생존 위주", "tank"));
  const money = el("input"); money.type = "number"; money.min = "0"; money.placeholder = "제한 없음"; money.style.width = "110px";
  const unit = el("select"); unit.append(new Option("디바인", "divine"), new Option("카오스", "chaos"));
  const go = el("button", "primary", "추천 받기");
  row.append(el("span", "dim", "목표"), goal, el("span", "dim", "예산"), money, unit, go);
  const log = el("div", "ailog");
  body.append(row, partRow, log);
  box.append(head, body);
  $("modal").classList.remove("hidden");
  const pct = v => `${v >= 0 ? "+" : ""}${v.toFixed(1)}%`;
  const cost = (c, rate) => rate && c >= rate ? `${(c / rate).toFixed(1)} 디바인 (${Math.round(c)} 카오스)` : `${c} 카오스`;
  let rate = null;   // chaos per divine, known after the first answer
  go.onclick = async () => {
    const parts = PARTS.map(p => p[0]).filter(id => partBox[id].checked);
    if (!parts.length) return toast("찾을 것을 하나 이상 고르세요.");
    go.disabled = true;
    log.replaceChildren(el("div", "dim", `후보를 계산하고 거래소에 가격을 묻는 중입니다… (${parts.length >= 5 ? "5~7분" : parts.length >= 2 ? "2~4분" : "1~2분"} 걸립니다)`));
    try {
      const r = await call("suggest", [goal.value, money.value === "" ? null : Number(money.value), unit.value, parts], false);
      rate = r.rate || rate;
      log.replaceChildren();
      const ko = n => (r.names && r.names[n]) || n;
      if (!r.options.length) log.append(el("div", null, "점수가 오르는 후보를 찾지 못했습니다. 지금 장비와 젬이 이미 좋습니다."));
      const applied = async (list, button, label) => {
        try {
          await call("suggest_apply", list);
          await loadTree();
          toast(label, true);
          button.textContent = "되돌리기";
          button.onclick = async () => { await call("suggest_undo", []); await loadTree(); toast("되돌렸습니다", true); button.disabled = true; };
          for (const x of log.querySelectorAll("button")) if (x !== button) x.disabled = true;   // the other numbers no longer hold
          log.append(el("div", "aisum", "빌드가 바뀌어 나머지 후보의 점수는 더 이상 맞지 않습니다. 추천 받기를 다시 눌러 주세요."));
        } catch (e) { toast(e.message); }
      };
      const title = o => o.kind === "gem" ? `보조 젬: ${ko(o.was)} → ${ko(o.name)}`
        : `${o.slotLabel || ko(o.slot)}${o.kind === "rare" ? ` (${o.tag || "희귀"})` : ""}: ${o.was ? ko(o.was) : "(빈 칸)"} → ${ko(o.name)}`;
      // a set to buy together comes first: it is what most people want to know
      if (r.bundle) {
        const b = r.bundle, steps = b.steps.map(st => r.options[st.index]);
        const line = el("div", "sug bundle");
        line.append(el("b", null, r.budget != null ? "예산 안에서 같이 사면 좋은 묶음" : "같이 사면 좋은 묶음"),
          el("span", "up", `  점수 ${pct(b.pobPct)}`), el("span", "dim", `  (피해 ${pct(b.dpsPct)}, 생존 ${pct(b.ehpPct)}) · 합계 약 ${cost(b.cost, rate)}`));
        b.steps.forEach((st, i) => line.append(el("div", "dim", `${i + 1}. ${title(steps[i])} · 여기까지 ${pct(st.totalPct)}`)));
        const all = el("button", "primary", "묶음 전부 바꾸기");
        all.onclick = () => applied(steps, all, "묶음을 적용했습니다");
        const last = el("div", "dim", "하나를 바꾼 상태에서 다음 것을 다시 계산해 고른 순서입니다. ");
        last.append(all);
        line.append(last);
        log.append(line);
      }
      for (const o of r.options) {
        const line = el("div", "sug" + (o.affordable === false ? " over" : ""));
        line.append(el("b", null, title(o)), el("span", "up", `  점수 ${pct(o.pobPct)}`), el("span", "dim", `  (피해 ${pct(o.dpsPct)}, 생존 ${pct(o.ehpPct)})`));
        const p = o.price || {};
        const second = el("div", "dim");
        let text = p.chaos != null ? `지금 가격 약 ${cost(p.chaos, rate)} · 매물 ${p.listed}개` : `가격 모름 (${p.error || "묻지 못함"})`;
        if (o.affordable === false) text += " · 예산을 넘습니다";
        if (o.share != null) text += ` · 상위 유저 ${Math.round(o.share * 100)}%가 사용`;
        if (o.links >= 6) text += " · 6링크 매물 기준";
        if (o.kind === "gem") text += ` · 레벨 ${o.level} 이상 기준`;
        second.textContent = text;
        const use = el("button", null, "바꾸기");
        use.onclick = () => applied([o], use, `${ko(o.name)}(으)로 바꿨습니다`);
        second.append(" ", use);
        if (p.url) { const a = el("a", null, "거래소에서 보기"); a.href = p.url; a.target = "_blank"; a.rel = "noopener"; second.append(" ", a); }
        line.append(second);
        // which numbers to look at when buying
        if (o.kind === "item" && o.lowPct != null && o.highPct - o.lowPct >= 0.2) {
          const rolls = (o.rolls || []).filter(x => x.spread >= 1);
          let advice = `수치에 따라 점수 ${pct(o.lowPct)} ~ ${pct(o.highPct)} (위 점수는 중간 수치 기준).`;
          if (rolls.length) advice += " 살 때 볼 옵션: " + rolls.map(x => `${ko(x.want)} ${x.higherIsBetter ? "이상" : "이하"} (최고 ${ko(x.best)})`).join(", ") + ".";
          else advice += " 어느 수치를 사도 차이가 작습니다.";
          if ((p.rolls || []).length) advice += " 가격은 이 수치 이상인 매물 기준입니다.";
          line.append(el("div", "dim", advice));
        }
        if (o.kind === "gem" && o.unseen) line.append(el("div", "down", `주의: PoB는 ${ko(o.was)}의 효과를 계산하지 못합니다(빼도 점수가 그대로입니다). 쓰는 이유가 있다면 바꾸지 마세요.`));
        if (o.flask) line.append(el("div", "down", `주의: ${ko(o.was)}의 옵션을 잃습니다. 이동 속도·상태 이상 면역처럼 계산에 안 잡히는 옵션이면 손해일 수 있습니다.`));
        if (o.kind === "rare") {
          line.append(el("div", "dim", "이 매물의 옵션: " + o.mods.join(" · ")),
            el("div", "dim", "이렇게 찾았습니다: " + o.need.map(n => n.show).join(", ") + (r.budget != null ? `, 가격 ${Math.round(r.budget)} 카오스 이하` : "") + ". 이 매물이 팔렸으면 같은 조건의 다른 매물을 보세요."));
          if (o.hint) line.append(el("div", "dim", `계산해 보니 주요 노드 ${ko(o.hint.was)}을(를) ${ko(o.hint.now)}(으)로 바꾸는 것이 가장 좋아서 그렇게 찾았습니다.`));
        }
        log.append(line);
      }
      for (const n of r.rareNotes || []) {
        const line = el("div", "dim");
        line.textContent = `${n.slotLabel || ko(n.slot)} (${n.tag || "희귀"}): ${n.need.map(x => x.show).join(", ")} 조건으로 ${n.listed}개를 찾아 ${n.tried.length}개를 계산했지만, 지금 것보다 좋은 매물이 없었습니다.`
          + (n.hint ? ` 주요 노드 ${ko(n.hint.was)}을(를) ${ko(n.hint.now)}(으)로 바꾼 군 주얼이면 점수 ${pct(n.hint.pobPct)}입니다.` : "");
        log.append(line);
      }
      if (r.flaskAdvice) {   // not a calculation: what other players carry in their flask slots
        const fa = r.flaskAdvice, box = el("div", "sug");
        box.append(el("b", null, `플라스크 비교`), el("span", "dim", `  ${fa.scope ? ko(fa.scope) + " " : ""}상위 유저 ${fa.n}명이 쓰는 것 중 이 빌드에 없는 것`));
        for (const x of fa.kinds) box.append(el("div", null, `${Math.round(x.share * 100)}%가 사용: ${ko(x.name)}`));
        for (const x of fa.mods) box.append(el("div", null, `${Math.round(x.share * 100)}%가 사용하는 옵션: ${ko(x.line)}`));
        box.append(el("div", "dim", "PoB는 생명력 플라스크나 출혈 면역 같은 효과를 계산하지 못해서, 점수 대신 다른 유저와 비교한 것입니다. 수치는 예시입니다."));
        log.append(box);
      }
      const notes = ["점수는 PoB 계산(피해 × 생존력)입니다. 가격은 싼 매물 다섯 개의 가운데 값(희귀 아이템은 그 매물의 값)이며, 부른 값이라 실제 거래가와 다를 수 있습니다. \"거래소에서 보기\"는 브라우저에서 거래소 사이트에 로그인되어 있어야 열립니다."];
      if (r.note) notes.push(r.note);
      if (!r.peers) notes.push("이 스킬을 쓰는 상위 유저 자료가 적어, 같은 전직과 전체 유저가 많이 쓰는 고유 아이템으로 찾았습니다.");
      log.append(el("div", "aisum", notes.join(" ")));
    } catch (e) { log.replaceChildren(el("div", "down", "추천하지 못했습니다: " + e.message)); }
    go.disabled = false;
  };
}

// ---------------------------------------------------------------- settings
async function openConfig(all) {
  const sections = await call("easy_config", [!!all], false);
  const box = $("modalBox");
  box.replaceChildren();
  const head = el("div", "mhead");
  const find = el("input"); find.placeholder = "설정 찾기"; find.style.width = "220px";
  const allL = el("label", "dim"); const allC = el("input"); allC.type = "checkbox"; allC.checked = !!all;
  allC.onchange = () => openConfig(allC.checked);
  allL.append(allC, " 이 빌드와 상관없는 설정도 보기");
  const close = el("button", null, "닫기 ✕"); close.onclick = closeModal;
  head.append(el("b", null, "설정"), find, allL, el("span", "grow"), el("span", "dim", "노란 글씨 = 이 빌드에서 바꾼 값"), close);
  const body = el("div", "mbody");
  const cfg = el("div", "cfg");
  for (const sec of sections) {
    const se = el("section");
    se.append(el("h4", null, `${sec.name} (${sec.options.length})`));
    for (const o of sec.options) {
      const row = el("div", "opt" + (o.set ? " set" : ""));
      row.dataset.find = (o.label + " " + o.en).toLowerCase();
      const name = el("span", null, o.label);
      if (o.tip) name.title = o.tip;
      let input;
      const send = v => call("easy_set_config", [o.var, v]).then(() => row.classList.toggle("set", v !== null && v !== false && v !== ""));
      if (o.type === "check") {
        input = el("input"); input.type = "checkbox"; input.checked = !!o.value;
        input.onchange = () => send(input.checked);
      } else if (o.type === "list") {
        input = el("select");
        for (const e of o.list) input.append(new Option(e.label, String(e.val)));
        input.value = String(o.value);
        input.onchange = () => { const e = o.list.find(e => String(e.val) === input.value); send(e ? e.val : input.value); };
      } else {
        input = el("input"); input.type = "number"; input.value = o.value ?? ""; input.placeholder = "기본";
        input.onchange = () => send(input.value === "" ? null : Number(input.value));
      }
      row.append(name, input);
      se.append(row);
    }
    cfg.append(se);
  }
  find.oninput = () => {
    const q = find.value.trim().toLowerCase();
    for (const r of cfg.querySelectorAll(".opt")) r.classList.toggle("hidden", !!q && !r.dataset.find.includes(q));
    for (const s of cfg.querySelectorAll("section")) s.classList.toggle("hidden", !s.querySelector(".opt:not(.hidden)"));
  };
  body.append(cfg);
  box.append(head, body);
  $("modal").classList.remove("hidden");
  find.focus();
}
function closeModal() { $("modal").classList.add("hidden"); }

// ---------------------------------------------------------------- passive tree
const view = { x: 0, y: 0, k: 0.05 };
let byId = new Map(), hover = null, hoverInfo = null, found = new Set();
const cv = $("tree"), ctx = cv.getContext("2d");
const RAD = [26, 42, 66, 46, 50, 60, 40];
// on a far zoom a node would be a single dot: keep it a few pixels wide, taken nodes a little more
const rad = (n, on) => Math.max(RAD[n.k] || 26, (on ? 4.2 : n.k === 0 ? 1.6 : 3) / view.k);   // by kind: normal, notable, keystone, mastery, socket, class start, ascendancy start

const sheets = new Map();   // sprite sheet file -> image (PoB's own tree pictures, served from its folder)
function sheet(file) {
  if (!sheets.has(file)) {
    const i = new Image();
    i.onload = () => { i.ready = true; drawTree(); };
    i.src = `/treeart/${tree.version}/${file}`;
    sheets.set(file, i);
  }
  return sheets.get(file);
}
const ART = ["normal", "notable", "keystone"];

async function loadTree() {
  if (!S) return;
  tree = await call("easy_tree", [], false);
  byId = new Map(tree.nodes.map(n => [n.id, n]));
  drawTree();
}

// nodes on the same ring of a group are joined along the ring, as in the game
function link(n, m) {
  const g = n.g != null && n.g === m.g && n.o === m.o && n.o > 0 && tree.groups[n.g];
  ctx.moveTo(n.x, n.y);
  if (!g || !tree.radii[n.o] || n.an == null || m.an == null) return ctx.lineTo(m.x, m.y);
  const a1 = n.an - Math.PI / 2, a2 = m.an - Math.PI / 2;
  let d = (a2 - a1) % (Math.PI * 2);
  if (d > Math.PI) d -= Math.PI * 2; else if (d < -Math.PI) d += Math.PI * 2;
  ctx.arc(g[0], g[1], tree.radii[n.o], a1, a1 + d, d < 0);
}

function visible(n) {
  if (n.a && n.a !== S.info.ascendancy) return false;      // other ascendancies
  if (n.k === 5) return S.alloc.includes(n.id);             // other classes' start points
  return true;
}

function sizeTree() {
  const r = $("treeWrap").getBoundingClientRect();
  const d = window.devicePixelRatio || 1;
  if (cv.width !== Math.round(r.width * d) || cv.height !== Math.round(r.height * d)) { cv.width = Math.round(r.width * d); cv.height = Math.round(r.height * d); }
}

function fitTree() {
  if (!tree) return;
  sizeTree();
  let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
  for (const n of tree.nodes) if (visible(n)) { x0 = Math.min(x0, n.x); x1 = Math.max(x1, n.x); y0 = Math.min(y0, n.y); y1 = Math.max(y1, n.y); }
  const w = cv.width, h = cv.height;
  view.k = Math.min(w / (x1 - x0 + 800), h / (y1 - y0 + 800));
  view.x = w / 2 - (x0 + x1) / 2 * view.k; view.y = h / 2 - (y0 + y1) / 2 * view.k;
  drawTree();
}

function drawTree() {
  if (!tree || !S || $("treeWrap").classList.contains("hidden")) return;
  sizeTree();
  const alloc = new Set(S.alloc);
  const path = new Set(hoverInfo && hoverInfo.path || []);
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  ctx.fillStyle = "#08090c"; ctx.fillRect(0, 0, cv.width, cv.height);
  ctx.setTransform(view.k, 0, 0, view.k, view.x, view.y);
  // links
  for (const pass of [0, 1, 2]) {
    ctx.beginPath();
    for (const n of tree.nodes) {
      if (!visible(n)) continue;
      for (const id of n.l) {
        const m = byId.get(id);
        if (!m || !visible(m) || n.k === 3 || m.k === 3) continue;
        if ((n.a || "") !== (m.a || "")) continue;             // no line from the tree into the ascendancy
        const on = alloc.has(n.id) && alloc.has(m.id);
        const way = !on && (path.has(n.id) || alloc.has(n.id)) && (path.has(m.id) || alloc.has(m.id)) && (path.has(n.id) || path.has(m.id));
        if ((pass === 0 && !on && !way) || (pass === 1 && on) || (pass === 2 && way)) link(n, m);
      }
    }
    ctx.strokeStyle = ["#3a3d47", "#e3c377", "#6fcf73"][pass];
    ctx.lineWidth = Math.max([9, 18, 18][pass], [1, 2.6, 2.6][pass] / view.k);
    ctx.stroke();
  }
  // nodes
  const x0 = -view.x / view.k - 100, y0 = -view.y / view.k - 100, x1 = (cv.width - view.x) / view.k + 100, y1 = (cv.height - view.y) / view.k + 100;
  for (const n of tree.nodes) {
    if (!visible(n) || n.x < x0 || n.x > x1 || n.y < y0 || n.y > y1) continue;
    const on = alloc.has(n.id), r = rad(n, on);
    ctx.beginPath(); ctx.arc(n.x, n.y, r, 0, Math.PI * 2);
    ctx.fillStyle = on ? (n.k === 2 ? "#f3dfa0" : n.k === 4 ? "#7ab8ff" : "#e3c377") : (n.k === 3 ? "#1b1d24" : "#262932");
    ctx.fill();
    const art = n.k <= 2 && n.ic && r * view.k > 6 && tree.art[ART[n.k] + (on ? "Active" : "Inactive")];
    const c = art && art.coords[n.ic];
    if (c) {
      const im = sheet(art.file);
      if (im.ready) {
        ctx.save(); ctx.beginPath(); ctx.arc(n.x, n.y, r, 0, Math.PI * 2); ctx.clip();
        ctx.drawImage(im, c[0], c[1], c[2], c[3], n.x - r, n.y - r, r * 2, r * 2);
        ctx.restore();
        ctx.beginPath(); ctx.arc(n.x, n.y, r, 0, Math.PI * 2);
      }
    }
    ctx.lineWidth = Math.max(n.k === 0 ? 7 : 11, 1 / view.k);
    ctx.strokeStyle = path.has(n.id) ? "#6fcf73" : on ? "#fff3c4" : n.k === 4 ? "#4a78b5" : n.k === 2 ? "#a98a45" : n.k === 1 ? "#8d7a4a" : "#555a66";
    ctx.stroke();
    if (found.has(n.id)) { ctx.beginPath(); ctx.arc(n.x, n.y, r + 26, 0, Math.PI * 2); ctx.lineWidth = 14; ctx.strokeStyle = "#ff5ad1"; ctx.stroke(); }
  }
  if (hover) { ctx.beginPath(); ctx.arc(hover.x, hover.y, (RAD[hover.k] || 26) + 14, 0, Math.PI * 2); ctx.lineWidth = 8; ctx.strokeStyle = "#fff"; ctx.stroke(); }
  // names of notables and keystones once zoomed in
  if (view.k > 0.16) {
    ctx.fillStyle = "#cfc9b8"; ctx.textAlign = "center"; ctx.font = `${Math.round(13 / view.k)}px "Malgun Gothic", sans-serif`;
    for (const n of tree.nodes) if (visible(n) && (n.k === 1 || n.k === 2)) ctx.fillText(n.n, n.x, n.y + (RAD[n.k] || 26) + 16 / view.k);
  }
}

function nodeAt(ev) {
  const r = cv.getBoundingClientRect(), d = window.devicePixelRatio || 1;
  const x = ((ev.clientX - r.left) * d - view.x) / view.k, y = ((ev.clientY - r.top) * d - view.y) / view.k;
  let best = null, bd = 1e9;
  for (const n of tree ? tree.nodes : []) {
    if (!visible(n)) continue;
    const rr = (RAD[n.k] || 26) + 14, dd = (n.x - x) ** 2 + (n.y - y) ** 2;
    if (dd < rr * rr && dd < bd) { best = n; bd = dd; }
  }
  return best;
}

function showTip(n, ev) {
  const tip = $("tip");
  if (!n) { tip.classList.add("hidden"); return; }
  tip.replaceChildren();
  const kind = ["", "주요 노드", "핵심 노드", "특화", "주얼 홈", "시작 지점", "전직 시작"][n.k];
  tip.append(el("div", "tn", n.n + (kind ? "  · " + kind : "")));
  for (const s of (hoverInfo && hoverInfo.id === n.id ? hoverInfo.stats : n.s)) tip.append(el("div", null, s));
  if (hoverInfo && hoverInfo.id === n.id) {
    const g = el("div", "gain");
    if (hoverInfo.alloc) g.append(el("div", "dim", "찍은 노드 · 누르면 뺍니다"));
    else if (hoverInfo.dist) {
      g.append(el("div", "dim", `찍으려면 포인트 ${hoverInfo.dist}개 (초록 길)`));
      const gn = hoverInfo.gain;
      if (gn) {
        const pct = (v, name) => { if (v == null || Math.abs(v) < 0.05) return; g.append(el("div", v > 0 ? "up" : "down", `${name} ${v > 0 ? "+" : ""}${v.toFixed(1)}%`)); };
        pct(gn.dps, "피해"); pct(gn.ehp, "실질 생명력");
        if (gn.life) g.append(el("div", gn.life > 0 ? "up" : "down", `생명력 ${gn.life > 0 ? "+" : ""}${n0(gn.life)}`));
        if (gn.es) g.append(el("div", gn.es > 0 ? "up" : "down", `에너지 보호막 ${gn.es > 0 ? "+" : ""}${n0(gn.es)}`));
        if (!g.querySelector(".up,.down")) g.append(el("div", "dim", "지금 빌드에서는 수치 변화가 없습니다"));
      }
    } else g.append(el("div", "dim", "여기까지 이어지는 길이 없습니다"));
    tip.append(g);
  }
  tip.classList.remove("hidden");
  const w = $("treeWrap").getBoundingClientRect();
  let x = ev.clientX - w.left + 16, y = ev.clientY - w.top + 16;
  if (x + tip.offsetWidth > w.width) x = ev.clientX - w.left - tip.offsetWidth - 12;
  if (y + tip.offsetHeight > w.height) y = Math.max(4, w.height - tip.offsetHeight - 4);
  tip.style.left = x + "px"; tip.style.top = y + "px";
}

let drag = null, hoverTimer = null, lastEv = null;
cv.onmousedown = ev => { drag = { x: ev.clientX, y: ev.clientY, vx: view.x, vy: view.y, moved: false }; cv.style.cursor = "grabbing"; };
window.addEventListener("mouseup", () => { if (drag) cv.style.cursor = "grab"; setTimeout(() => drag = null, 0); });
cv.onmousemove = ev => {
  const d = window.devicePixelRatio || 1;
  if (drag) {
    if (Math.abs(ev.clientX - drag.x) + Math.abs(ev.clientY - drag.y) > 4) drag.moved = true;
    view.x = drag.vx + (ev.clientX - drag.x) * d; view.y = drag.vy + (ev.clientY - drag.y) * d;
    showTip(null); drawTree(); return;
  }
  lastEv = ev;
  const n = nodeAt(ev);
  if (n !== hover) {
    hover = n; hoverInfo = null; clearTimeout(hoverTimer);
    if (n) hoverTimer = setTimeout(async () => {
      try {
        const info = await call("easy_node", [n.id], false);
        if (hover !== n) return;
        hoverInfo = info; drawTree(); showTip(n, lastEv);
        if (info.dist) { info.gain = await call("easy_node_gain", [n.id], false); if (hover === n) showTip(n, lastEv); }
      } catch (e) { /* shown as a toast */ }
    }, 120);
    drawTree();
  }
  showTip(n, ev);
};
cv.onmouseleave = () => { hover = null; hoverInfo = null; showTip(null); drawTree(); };
cv.addEventListener("wheel", ev => {
  ev.preventDefault();
  const r = cv.getBoundingClientRect(), d = window.devicePixelRatio || 1;
  const mx = (ev.clientX - r.left) * d, my = (ev.clientY - r.top) * d;
  const k = Math.max(0.02, Math.min(1.2, view.k * (ev.deltaY < 0 ? 1.2 : 1 / 1.2)));
  view.x = mx - (mx - view.x) * k / view.k; view.y = my - (my - view.y) * k / view.k; view.k = k;
  drawTree();
}, { passive: false });
cv.onclick = async ev => {
  if (drag && drag.moved) return;
  const n = nodeAt(ev);
  if (!n) return;
  if (n.k === 3) return pickMastery(n);
  await call("easy_toggle_node", [n.id]);
  hoverInfo = null;
  if (S.alloc.some(id => !byId.has(id))) await loadTree();   // a cluster jewel opened new nodes
};

async function pickMastery(n) {
  const info = await call("easy_node", [n.id], false);
  if (!info.alloc && !info.dist) return toast("이 특화까지 이어지는 길이 없습니다. 같은 묶음의 주요 노드를 먼저 찍으세요.");
  const box = $("modalBox");
  box.replaceChildren();
  const head = el("div", "mhead");
  const close = el("button", null, "닫기 ✕"); close.onclick = closeModal;
  head.append(el("b", null, info.name), el("span", "dim", "효과 하나를 고르세요"), el("span", "grow"));
  if (info.alloc) {
    const off = el("button", "danger", "이 특화 빼기");
    off.onclick = async () => { await call("easy_toggle_node", [n.id]); closeModal(); };
    head.append(off);
  }
  head.append(close);
  const body = el("div", "mbody");
  for (const o of info.options || []) {
    const d = el("div", "mast" + (o.selected ? " sel" : "") + (o.taken ? " taken" : ""));
    for (const s of o.stats) d.append(el("div", null, s));
    if (o.taken) d.append(el("div", "dim", "다른 특화에서 이미 고른 효과"));
    else d.onclick = async () => { await call("easy_toggle_node", [n.id, o.effect]); closeModal(); };
    body.append(d);
  }
  box.append(head, body);
  $("modal").classList.remove("hidden");
}

$("treeSearch").oninput = () => {
  const q = $("treeSearch").value.trim().toLowerCase();
  found = new Set();
  if (q.length >= 2 && tree) for (const n of tree.nodes) if (visible(n) && (n.n.toLowerCase().includes(q) || n.s.some(s => s.toLowerCase().includes(q)))) found.add(n.id);
  drawTree();
};

// ---------------------------------------------------------------- buttons
$("btnHome").onclick = showHome;
$("btnNew").onclick = () => { $("newForm").classList.toggle("hidden"); $("importForm").classList.add("hidden"); };
$("btnImport").onclick = () => { $("importForm").classList.toggle("hidden"); $("newForm").classList.add("hidden"); };
$("btnCreate").onclick = () => openBuild(() => call("new", [$("newName").value, $("newClass").value, $("newAsc").value === "None" ? null : $("newAsc").value], false));
$("btnDoImport").onclick = () => { $("importMsg").textContent = "가져오는 중…"; openBuild(() => call("import", [$("importText").value], false)).finally(() => $("importMsg").textContent = ""); };
$("homeSearch").oninput = showHome;
$("buildName").onchange = () => {};
$("btnSave").onclick = async () => { const r = await call("save", [$("buildName").value], false); S.info.name = r.name; toast(`저장했습니다: ${r.name}`, true); };
$("btnCode").onclick = async () => { const r = await call("code", [], false); await navigator.clipboard.writeText(r.code); toast("PoB 코드를 복사했습니다. PoB의 '빌드 가져오기'에 붙여 넣을 수 있습니다.", true); };
$("btnConfig").onclick = () => openConfig(false);
$("btnAi").onclick = openAi;
$("btnSuggest").onclick = openSuggest;
$("btnUndo").onclick = () => call("easy_undo", [false]);
$("btnRedo").onclick = () => call("easy_undo", [true]);
$("btnFit").onclick = fitTree;
$("level").onchange = () => call("easy_set_level", [Number($("level").value)]);
$("autoLevel").onchange = () => call("easy_set_level", [$("autoLevel").checked ? null : Number($("level").value)]);
for (const b of document.querySelectorAll(".tabs button[data-tab]")) b.onclick = () => showTab(b.dataset.tab);
$("modal").onclick = ev => { if (ev.target === $("modal")) closeModal(); };
window.addEventListener("keydown", ev => { if (ev.key === "Escape") closeModal(); });
window.addEventListener("resize", () => drawTree());
boot();
