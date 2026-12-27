-- Own-AI panel docked on the right side of the Path of Building window.
--
-- The panel only takes the request (which goal, start, stop) and shows what comes back.
-- ai_agent.py (a separate process) picks the request up through the bridge socket and runs the
-- tree search of 자체AI/탐색/search.lua on the build shown in this window, one round at a time.
--
-- Loaded by gui_bridge.lua after PoB has started. Exposes:
--   panel.frameInput()   call before PoB handles this frame's input
--   panel.draw()         call after PoB has drawn
--   panel.api            functions the agent calls through the socket

local PANEL_W = 440
local TEXT_H = 16
local PAD = 10

local ai = {
	open = false,
	messages = {},   -- { role = "info"|"step"|"result"|"error", text = "..." }
	request = nil,   -- goal waiting for the agent
	stop = false,
	busy = false,
	status = nil,
	goal = "balance",
	scroll = 0,      -- lines scrolled up from the bottom
	agentSeen = 0,   -- GetTime() of the agent's last poll
}

local realScreenSize = GetVirtualScreenSize
-- While the panel is open PoB lays itself out in the remaining width.
function GetVirtualScreenSize()
	local w, h = realScreenSize()
	if ai.open then return w - PANEL_W, h end
	return w, h
end

local function panelRect()
	local w, h = realScreenSize()
	return w - PANEL_W, 0, PANEL_W, h
end

local host = new("ControlHost"):ControlHost()
local controls = host.controls

controls.close = new("ButtonControl"):ButtonControl(nil, {
	function() local x = panelRect() return x + PANEL_W - 30 end, 6, 22, 22 }, "X", function()
	ai.open = false
end)

local GOALS = { { "balance", "고르게" }, { "dps", "피해 위주" }, { "tank", "생존 위주" } }
for i, g in ipairs(GOALS) do
	controls["goal" .. i] = new("ButtonControl"):ButtonControl(nil, {
		function() local x = panelRect() return x + PAD + (i - 1) * 104 end, 44, 100, 24 },
		function() return (ai.goal == g[1] and "^xD9A066[ " .. g[2] .. " ]" or g[2]) end,
		function() ai.goal = g[1] end)
	controls["goal" .. i].enabled = function() return not ai.busy end
end
controls.start = new("ButtonControl"):ButtonControl(nil, {
	function() local x = panelRect() return x + PAD end, 76, 150, 26 }, "트리 다듬기 시작", function()
	ai.messages, ai.scroll = {}, 0
	ai.request, ai.kind, ai.stop = ai.goal, "tree", false
	ai.busy, ai.status, ai.asked = true, "자체 AI를 부르는 중", GetTime()
end)
controls.start.enabled = function() return not ai.busy end

-- Suggestions that cost money (other unique items and support gems), priced on the trade site when asked
local BUDGETS = { { nil, nil, "제한 없음" }, { 50, "chaos", "50 카오스" }, { 1, "divine", "1 디바인" }, { 5, "divine", "5 디바인" },
	{ 20, "divine", "20 디바인" }, { 100, "divine", "100 디바인" } }
ai.budget = 1
controls.suggest = new("ButtonControl"):ButtonControl(nil, {
	function() local x = panelRect() return x + PAD end, 108, 150, 26 }, "장비·젬 추천", function()
	ai.messages, ai.scroll = {}, 0
	ai.request, ai.kind, ai.stop = ai.goal, "suggest", false
	ai.busy, ai.status, ai.asked = true, "자체 AI를 부르는 중", GetTime()
end)
controls.suggest.enabled = function() return not ai.busy end
controls.budget = new("ButtonControl"):ButtonControl(nil, {
	function() local x = panelRect() return x + PAD + 156 end, 108, 180, 26 },
	function() return "예산: " .. BUDGETS[ai.budget][3] end,
	function() ai.budget = ai.budget % #BUDGETS + 1 end)
controls.budget.enabled = function() return not ai.busy end
-- What a suggestion run looks for. Every part costs questions to the trade site, so fewer parts answer sooner.
local PARTS = { { nil, "전부 (2~4분)" }, { "unique", "고유 아이템·보조 젬" }, { "gear", "희귀 방어구·장신구" },
	{ "weapon", "희귀 무기·보조 장비" }, { "jewel,cluster,flask", "주얼·군 주얼·플라스크" } }
ai.parts = 1
controls.parts = new("ButtonControl"):ButtonControl(nil, {
	function() local x = panelRect() return x + PAD end, 140, 336, 26 },
	function() return "찾을 것: " .. PARTS[ai.parts][2] end,
	function() ai.parts = ai.parts % #PARTS + 1 end)
controls.parts.enabled = function() return not ai.busy end
controls.stop = new("ButtonControl"):ButtonControl(nil, {
	function() local x = panelRect() return x + PAD + 156 end, 76, 80, 26 }, "멈추기", function()
	ai.stop = true
	ai.status = "이번 단계가 끝나면 멈춥니다"
end)
controls.stop.enabled = function() return ai.busy and not ai.stop end

-- Button shown when the panel is closed
local opener = new("ControlHost"):ControlHost()
opener.controls.open = new("ButtonControl"):ButtonControl(nil, {
	function() local w = realScreenSize() return w - 116 end, 4, 108, 20 }, "AI (F2)", function()
	ai.open = true
end)

-- Korean / English switch, shown next to the AI button and in the panel header
local function langLabel() return (Korean and Korean.on) and "English" or "한글" end
local function toggleLanguage()
	if not Korean then return end
	Korean.protectEditing()
	local on = Korean.toggle()
	if on and not Korean.hasGameData then
		table.insert(ai.messages, { role = "info", text = "한글 사전(아이템·옵션 이름)이 아직 없습니다. 인터넷에 연결된 상태로 PoB를 다시 실행하면 만들어집니다." })
	end
end
opener.controls.lang = new("ButtonControl"):ButtonControl(nil, {
	function() local w = realScreenSize() return w - 116 - 76 end, 4, 70, 20 }, langLabel, toggleLanguage)
controls.lang = new("ButtonControl"):ButtonControl(nil, {
	function() local x = panelRect() return x + PANEL_W - 30 - 76 end, 6, 70, 22 }, langLabel, toggleLanguage)

-- Text wrapping -------------------------------------------------------------
local charW = {}
local function widthOf(ch)
	local w = charW[ch]
	if not w then
		w = DrawStringWidth(TEXT_H, "VAR", ch)
		charW[ch] = w
	end
	return w
end

local function wrap(text, maxW)
	local lines = {}
	for para in (text .. "\n"):gmatch("([^\n]*)\n") do
		local line, lineW, lastBreak, lastBreakW = {}, 0, nil, 0
		for ch in para:gmatch("[%z\1-\127\194-\244][\128-\191]*") do
			local w = widthOf(ch)
			if lineW + w > maxW and #line > 0 then
				if lastBreak and ch ~= " " then
					-- move the word in progress to the next line
					local rest = {}
					for i = lastBreak + 1, #line do rest[#rest + 1] = line[i] end
					for i = #line, lastBreak, -1 do line[i] = nil end
					lines[#lines + 1] = table.concat(line)
					line, lineW = rest, lineW - lastBreakW
				else
					lines[#lines + 1] = table.concat(line)
					line, lineW = {}, 0
				end
				lastBreak = nil
			end
			if not (ch == " " and #line == 0) then
				line[#line + 1] = ch
				lineW = lineW + w
				if ch == " " then lastBreak, lastBreakW = #line, lineW end
			end
		end
		lines[#lines + 1] = table.concat(line)
	end
	return lines
end

local roleColor = { info = "^8", step = "^7", result = "^xD9A066", error = "^xFF6060" }

local function linesFor(msg, maxW)
	if msg.wrappedFor ~= msg.text then
		local out = {}
		for _, l in ipairs(wrap(msg.text, maxW)) do out[#out + 1] = (roleColor[msg.role] or "^7") .. l end
		out[#out + 1] = ""
		msg.lines, msg.wrappedFor = out, msg.text
	end
	return msg.lines
end

-- Per-frame hooks -----------------------------------------------------------
local function cursorInPanel()
	if not ai.open then return false end
	local x, y, w, h = panelRect()
	local cx, cy = GetCursorPos()
	return cx >= x and cx < x + w and cy >= y and cy < y + h
end

local function compact(events)
	local n = 0
	local maxIndex = 0
	for k in pairs(events) do if type(k) == "number" and k > maxIndex then maxIndex = k end end
	for i = 1, maxIndex do
		local e = events[i]
		events[i] = nil
		if e then
			n = n + 1
			events[n] = e
		end
	end
end

local panel = { api = {} }

function panel.frameInput()
	if Korean then
		Korean.quiet, Korean.editing = 0, 0
		if Korean.on then
			Korean.protectEditing()
			Korean.hookWrapping()
			Korean.fitLabels()
		end
	end
	local events = main.inputEvents
	if not events then return end
	-- F2 toggles the panel from anywhere
	for i, e in ipairs(events) do
		if e.type == "KeyDown" and e.key == "F2" then
			ai.open = not ai.open
			events[i] = { type = "none" }
		end
	end
	if not ai.open then
		local w, h = realScreenSize()
		opener:ProcessControlsInput(events, { x = w - 200, y = 0, width = 200, height = 28 })
		compact(events)
		return
	end
	local x, y, w, h = panelRect()
	local inPanel = cursorInPanel()
	for i, e in ipairs(events) do
		if (e.key == "WHEELUP" or e.key == "WHEELDOWN") and inPanel then
			if e.type == "KeyUp" then
				ai.scroll = math.max(0, ai.scroll + (e.key == "WHEELUP" and 3 or -3))
			end
			events[i] = { type = "none" }
		end
	end
	if inPanel then
		host:ProcessControlsInput(events, { x = x, y = y, width = w, height = h })
		compact(events)
		-- clicks that landed on the panel must not leak into PoB
		for i = #events, 1, -1 do
			local e = events[i]
			if e.key and (e.key:match("BUTTON") or e.key:match("WHEEL")) then table.remove(events, i) end
		end
	end
end

local INTRO = "지금 열려 있는 빌드의 패시브 트리를 다듬습니다.\n\n"
	.. "덜 중요한 노드를 빼고, 그 포인트를 PoB 점수(피해 x 생존력)가 가장 많이 오르는 곳에 다시 찍어 봅니다. "
	.. "그다음 마스터리도 봅니다: 찍혀 있는 것의 효과를 더 좋은 것으로 바꾸고, 가치가 있으면 새 마스터리를 찍습니다. "
	.. "점수가 오를 때만 바꾸고, 장비·젬·포인트 수는 그대로 둡니다.\n\n"
	.. "목표를 고르고 [트리 다듬기 시작]을 누르세요. 한 단계마다 몇 초씩 화면이 멈춥니다.\n"
	.. "바뀐 트리가 마음에 안 들면 트리 탭에서 Ctrl+Z로 한 단계씩 되돌립니다.\n\n"
	.. "[장비·젬 추천]은 이 스킬의 상위 유저들이 쓰는 고유 아이템과 보조 젬을 넣어 보고, 점수가 오르는 것을 "
	.. "지금 한국 거래소 가격과 함께 알려 줍니다. 희귀 아이템(방어구, 장신구, 무기, 주얼, 군 주얼)과 플라스크도 찾아보고, 같이 사면 좋은 묶음도 알려 줍니다. "
	.. "[찾을 것]에서 한 가지만 고르면 더 빨리 끝납니다. "
	.. "거래소가 허용하는 속도에 맞춰 묻기 때문에 전부 찾으면 2~4분 걸립니다. 빌드는 바꾸지 않습니다. "
	.. "옆의 예산 버튼을 누르면 예산이 바뀝니다."

function panel.draw()
	if Korean then Korean.quiet = 1 end -- the panel's own text is shown as written
	SetDrawLayer(1200)
	if not ai.open then
		opener:DrawControls({ x = 0, y = 0, width = 0, height = 0 })
		SetDrawLayer(0)
		if Korean then Korean.quiet = 0 end
		return
	end
	local x, y, w, h = panelRect()
	SetViewport()
	SetDrawColor(0.05, 0.05, 0.06)
	DrawImage(nil, x, y, w, h)
	SetDrawColor(0.35, 0.35, 0.35)
	DrawImage(nil, x, y, 2, h)
	DrawImage(nil, x, 34, w, 1)
	DrawImage(nil, x, 174, w, 1)
	SetDrawColor(1, 1, 1)
	DrawString(x + PAD, 9, "LEFT", 18, "VAR BOLD", "^xD9A066자체 AI")

	local top, bottom = 182, h - 12
	local maxW = w - PAD * 2 - 4
	local all = {}
	if #ai.messages == 0 and not ai.busy then
		for _, l in ipairs(wrap(INTRO, maxW)) do all[#all + 1] = "^8" .. l end
	end
	for _, msg in ipairs(ai.messages) do
		for _, l in ipairs(linesFor(msg, maxW)) do all[#all + 1] = l end
	end
	-- nobody took the request: the helper program is gone. Unlock the buttons and say so (the line below)
	-- instead of waiting for ever.
	if ai.request and GetTime() - ai.agentSeen > 8000 and GetTime() - (ai.asked or 0) > 8000 then
		ai.request, ai.busy, ai.status = nil, false, nil
	end
	if ai.busy then
		local dots = string.rep(".", 1 + math.floor(GetTime() / 400) % 3)
		all[#all + 1] = "^xD9A066" .. (ai.status or "찾는 중") .. dots
	elseif GetTime() - ai.agentSeen > 5000 then
		for _, l in ipairs(wrap("자체 AI 프로그램이 응답하지 않습니다. PoB를 실행.bat으로 다시 실행해 주세요.", maxW)) do
			all[#all + 1] = "^xFF9040" .. l
		end
	end
	local visible = math.floor((bottom - top) / TEXT_H)
	ai.scroll = math.max(0, math.min(ai.scroll, math.max(0, #all - visible)))
	local first = math.max(1, #all - ai.scroll - visible + 1)
	local last = math.min(#all, first + visible - 1)
	local ty = top
	for i = first, last do
		DrawString(x + PAD, ty, "LEFT", TEXT_H, "VAR", all[i])
		ty = ty + TEXT_H
	end
	host:DrawControls({ x = x, y = y, width = w, height = h })
	SetDrawLayer(0)
	if Korean then Korean.quiet = 0 end
end

-- Functions the agent calls through the socket ------------------------------
function panel.api.ai_poll()
	ai.agentSeen = GetTime()
	local goal = ai.request
	ai.request = nil
	local b = BUDGETS[ai.budget]
	return { request = goal, kind = ai.kind or "tree", budget = b[1], unit = b[2], parts = PARTS[ai.parts][1],
		stop = ai.stop, open = ai.open, busy = ai.busy }
end

function panel.api.ai_push(role, text)
	ai.agentSeen = GetTime()
	table.insert(ai.messages, { role = role, text = text })
	ai.scroll = 0
	return true
end

function panel.api.ai_status(busy, status)
	ai.agentSeen = GetTime()
	ai.busy, ai.status = busy and true or false, status
	if not ai.busy then
		ai.stop = false
		-- a list of suggestions is read from its first line (the set to buy together); tree steps from the latest
		if ai.kind == "suggest" then ai.scroll = math.huge end
	end
	return true
end

-- search.lua was written for the windowless engine, where "run one frame" recalculates the build.
-- Inside the real window a frame is already running, so only the recalculation is done.
if not runCallback then
	function runCallback(name)
		local b = main.modes["BUILD"]
		if name == "OnFrame" and b and b.buildFlag then
			b.buildFlag = false
			b.calcsTab:BuildOutput()
		end
	end
end

function panel.api.ai_load(path)
	if main.mode ~= "BUILD" then return { error = "빌드를 먼저 여세요." } end
	build = main.modes["BUILD"]
	if not search then dofile(path) end
	return { ok = true }
end

-- One round of the search on the build in the window. Node names come back in the language shown.
function panel.api.ai_round(dpsWeight, ehpWeight)
	if main.mode ~= "BUILD" then return { error = "빌드를 먼저 여세요." } end
	if not search then return { error = "자체 AI(search.lua)가 올라오지 않았습니다." } end
	build = main.modes["BUILD"]
	local dkjson = require "dkjson"
	local r = dkjson.decode(search.round(dpsWeight, ehpWeight, 5, 6))
	if r.error then return { error = "점수를 낼 수 없습니다. 주 스킬과 장비가 있는지 확인하세요." } end
	local function names(list)
		local out = {}
		for i, n in ipairs(list or {}) do
			out[i] = (Korean and Korean.on) and Korean.tr(n) or n
		end
		return out
	end
	r.removed, r.added = names(r.removed), names(r.added)
	build.buildFlag = true -- the window redraws its own numbers on the next frame
	return r
end

-- Names of items, gems and slots in the language shown
local SLOT_KO = { ["Weapon 1"] = "무기", ["Weapon 2"] = "보조장비", Helmet = "투구", ["Body Armour"] = "갑옷", Gloves = "장갑",
	Boots = "장화", Amulet = "목걸이", ["Ring 1"] = "반지 1", ["Ring 2"] = "반지 2", Belt = "허리띠",
	["Flask 1"] = "플라스크 1", ["Flask 2"] = "플라스크 2", ["Flask 3"] = "플라스크 3", ["Flask 4"] = "플라스크 4", ["Flask 5"] = "플라스크 5" }
function panel.api.ai_names(list)
	local out = {}
	for _, n in ipairs(list or {}) do
		if Korean and Korean.on then
			local ok, res = pcall(Korean.tr, n)
			out[n] = SLOT_KO[n] or (ok and res) or n
		else
			out[n] = n
		end
	end
	return out
end

-- Open/close the panel and optionally start (used for testing). kind: "tree" (default) or "suggest"
function panel.api.ai_open(open, goal, kind, budget, parts)
	ai.open = open ~= false
	if budget then ai.budget = budget end
	if parts then ai.parts = parts end
	if goal then
		ai.kind = kind or "tree"
		ai.goal, ai.request, ai.stop = goal, goal, false
		ai.asked = math.huge   -- started by a test, which may leave the window in the background: never given up on
		ai.busy, ai.status = true, "자체 AI를 부르는 중"
	end
	return ai.open
end

function panel.api.set_language(lang)
	if not Korean then error("Korean support did not load") end
	Korean.protectEditing()
	return Korean.set(lang == "ko") and "ko" or "en"
end

function panel.api.ai_messages()
	return { messages = ai.messages, busy = ai.busy, status = ai.status }
end

return panel
