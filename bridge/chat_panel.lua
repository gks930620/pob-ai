-- Claude chat panel docked on the right side of the Path of Building window.
--
-- The panel only collects what the user types and shows what comes back.
-- chat_agent.py (a separate process) picks the questions up through the bridge
-- socket, runs the user's own Claude Code, and pushes the answer back.
--
-- Loaded by gui_bridge.lua after PoB has started. Exposes:
--   chatPanel.frameInput()   call before PoB handles this frame's input
--   chatPanel.draw()         call after PoB has drawn
--   chatPanel.api            functions the agent calls through the socket

local PANEL_W = 440
local TEXT_H = 16
local PAD = 10

local chat = {
	open = false,
	messages = {},   -- { role = "user"|"claude"|"info"|"error", text = "..." }
	outbox = {},     -- questions waiting for the agent
	busy = false,
	status = nil,
	scroll = 0,      -- lines scrolled up from the bottom
	agentSeen = 0,   -- GetTime() of the agent's last poll
	resetRequested = false,
}

local realScreenSize = GetVirtualScreenSize
-- While the panel is open PoB lays itself out in the remaining width.
function GetVirtualScreenSize()
	local w, h = realScreenSize()
	if chat.open then return w - PANEL_W, h end
	return w, h
end

local function panelRect()
	local w, h = realScreenSize()
	return w - PANEL_W, 0, PANEL_W, h
end

local host = new("ControlHost"):ControlHost()
local controls = host.controls

local function send(text)
	text = (text or ""):gsub("^%s+", ""):gsub("%s+$", "")
	if text == "" or chat.busy then return end
	table.insert(chat.messages, { role = "user", text = text })
	table.insert(chat.outbox, text)
	chat.busy, chat.status, chat.scroll = true, "Claude에게 보내는 중", 0
	controls.input:SetText("")
end

controls.input = new("EditControl"):EditControl(nil, {
	function() local x = panelRect() return x + PAD end,
	function() local _, _, _, h = panelRect() return h - 34 end,
	PANEL_W - PAD * 2 - 64, 24 }, "", nil, nil, 2000)
controls.input.enterFunc = function(buf) send(buf) end
controls.send = new("ButtonControl"):ButtonControl({ "LEFT", controls.input, "RIGHT" }, { 4, 0, 60, 24 }, "보내기", function()
	send(controls.input.buf)
end)
controls.send.enabled = function() return not chat.busy end
controls.close = new("ButtonControl"):ButtonControl(nil, {
	function() local x = panelRect() return x + PANEL_W - 30 end, 6, 22, 22 }, "X", function()
	chat.open = false
	host:SelectControl(nil)
end)
controls.reset = new("ButtonControl"):ButtonControl(nil, {
	function() local x = panelRect() return x + PANEL_W - 116 end, 6, 80, 22 }, "새 대화", function()
	chat.messages, chat.scroll, chat.resetRequested = {}, 0, true
end)
controls.reset.enabled = function() return not chat.busy end

-- Button shown when the panel is closed
local opener = new("ControlHost"):ControlHost()
opener.controls.open = new("ButtonControl"):ButtonControl(nil, {
	function() local w = realScreenSize() return w - 116 end, 4, 108, 20 }, "Claude (F2)", function()
	chat.open = true
	host:SelectControl(controls.input)
end)

-- Korean / English switch, shown next to the Claude button and in the panel header
local function langLabel() return (Korean and Korean.on) and "English" or "한글" end
local function toggleLanguage()
	if not Korean then return end
	Korean.protectEditing()
	local on = Korean.toggle()
	if on and not Korean.hasGameData then
		table.insert(chat.messages, { role = "info", text = "한글 사전(아이템·옵션 이름)이 아직 없습니다. 인터넷에 연결된 상태로 PoB를 start_pob.py로 다시 실행하면 만들어집니다." })
	end
end
opener.controls.lang = new("ButtonControl"):ButtonControl(nil, {
	function() local w = realScreenSize() return w - 116 - 76 end, 4, 70, 20 }, langLabel, toggleLanguage)
controls.lang = new("ButtonControl"):ButtonControl(nil, {
	function() local x = panelRect() return x + PANEL_W - 116 - 76 end, 6, 70, 22 }, langLabel, toggleLanguage)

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

local roleStyle = {
	user = { prefix = "나", color = "^x7FC8FF" },
	claude = { prefix = "Claude", color = "^7" },
	info = { prefix = nil, color = "^8" },
	error = { prefix = "오류", color = "^xFF6060" },
}

local function linesFor(msg, maxW)
	if msg.wrappedFor ~= msg.text then
		local style = roleStyle[msg.role] or roleStyle.info
		local body = wrap(msg.text, maxW)
		local out = {}
		if style.prefix then out[1] = style.color .. style.prefix end
		for _, l in ipairs(body) do out[#out + 1] = (msg.role == "user" and "^xC8E4FF" or style.color) .. l end
		out[#out + 1] = ""
		msg.lines, msg.wrappedFor = out, msg.text
	end
	return msg.lines
end

-- Per-frame hooks -----------------------------------------------------------
local function cursorInPanel()
	if not chat.open then return false end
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

local chatPanel = { api = {} }

function chatPanel.frameInput()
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
			chat.open = not chat.open
			host:SelectControl(chat.open and controls.input or nil)
			events[i] = { type = "none" }
		end
	end
	if not chat.open then
		local w, h = realScreenSize()
		opener:ProcessControlsInput(events, { x = w - 200, y = 0, width = 200, height = 28 })
		compact(events)
		return
	end
	local x, y, w, h = panelRect()
	local inPanel = cursorInPanel()
	for i, e in ipairs(events) do
		if e.key == "WHEELUP" or e.key == "WHEELDOWN" then
			if inPanel then
				if e.type == "KeyUp" then
					chat.scroll = math.max(0, chat.scroll + (e.key == "WHEELUP" and 3 or -3))
				end
				events[i] = { type = "none" }
			end
		elseif e.type == "KeyDown" and e.key and e.key:match("BUTTON") and not inPanel then
			host:SelectControl(nil) -- clicked back into PoB: give the keyboard back
		end
	end
	if inPanel or host.selControl then
		host:ProcessControlsInput(events, { x = x, y = y, width = w, height = h })
		compact(events)
		-- Whatever is left must not leak into PoB: keys while typing here,
		-- and clicks that landed on the panel.
		for i = #events, 1, -1 do
			local e = events[i]
			local isMouse = e.key and (e.key:match("BUTTON") or e.key:match("WHEEL"))
			if (isMouse and inPanel) or (not isMouse and host.selControl) then
				table.remove(events, i)
			end
		end
	end
end

function chatPanel.draw()
	if Korean then Korean.quiet = 1 end -- the panel's own text is shown as written
	SetDrawLayer(1200)
	if not chat.open then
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
	DrawImage(nil, x, h - 44, w, 1)
	SetDrawColor(1, 1, 1)
	DrawString(x + PAD, 9, "LEFT", 18, "VAR BOLD", "^xD9A066Claude")

	-- conversation, newest at the bottom
	local top, bottom = 42, h - 52
	local maxW = w - PAD * 2 - 4
	local all = {}
	if #chat.messages == 0 then
		for _, l in ipairs(wrap("지금 열려 있는 빌드에 대해 물어보세요.\n\n예) 이 빌드 문제점 알려줘\n예) 6포인트 안에서 DPS 제일 오르는 노드 찍어줘\n예) 서포트 젬 뭘로 바꾸면 좋아?", maxW)) do
			all[#all + 1] = "^8" .. l
		end
	end
	for _, msg in ipairs(chat.messages) do
		for _, l in ipairs(linesFor(msg, maxW)) do all[#all + 1] = l end
	end
	if chat.busy then
		local dots = string.rep(".", 1 + math.floor(GetTime() / 400) % 3)
		all[#all + 1] = "^xD9A066" .. (chat.status or "생각하는 중") .. dots
	elseif GetTime() - chat.agentSeen > 5000 then
		for _, l in ipairs(wrap("Claude 연결 프로그램이 응답하지 않습니다. PoB를 start_pob.py로 다시 실행해 주세요.", maxW)) do
			all[#all + 1] = "^xFF9040" .. l
		end
	end
	local visible = math.floor((bottom - top) / TEXT_H)
	chat.scroll = math.max(0, math.min(chat.scroll, math.max(0, #all - visible)))
	local last = #all - chat.scroll
	local first = math.max(1, last - visible + 1)
	local ty = bottom - (last - first + 1) * TEXT_H
	for i = first, last do
		DrawString(x + PAD, ty, "LEFT", TEXT_H, "VAR", all[i])
		ty = ty + TEXT_H
	end
	if chat.scroll > 0 then
		SetDrawColor(1, 1, 1)
		DrawString(x + w - PAD, bottom - TEXT_H, "RIGHT_X", 14, "VAR", "^8아래에 더 있음")
	end
	host:DrawControls({ x = x, y = y, width = w, height = h })
	SetDrawLayer(0)
	if Korean then Korean.quiet = 0 end
end

-- Functions the agent calls through the socket ------------------------------
function chatPanel.api.chat_poll()
	chat.agentSeen = GetTime()
	local out, reset = chat.outbox, chat.resetRequested
	chat.outbox, chat.resetRequested = {}, false
	-- where the text box is, in window pixels, so the helper can place a real
	-- Windows text box over it (PoB itself cannot receive Korean keyboard input)
	local x, _, _, h = panelRect()
	local sw = GetScreenSize()
	local vw = realScreenSize()
	local scale = (sw and vw and vw > 0) and sw / vw or 1
	return { prompts = out, reset = reset, open = chat.open, busy = chat.busy,
		input = { x = (x + PAD) * scale, y = (h - 34) * scale, w = (PANEL_W - PAD * 2 - 64) * scale, h = 24 * scale } }
end

function chatPanel.api.chat_push(role, text, replaceLast)
	chat.agentSeen = GetTime()
	local last = chat.messages[#chat.messages]
	if replaceLast and last and last.role == role then
		last.text = text
	else
		table.insert(chat.messages, { role = role, text = text })
	end
	return true
end

function chatPanel.api.chat_status(busy, status)
	chat.agentSeen = GetTime()
	chat.busy, chat.status = busy and true or false, status
	return true
end

-- Open/close the panel and optionally submit a question (used for testing)
function chatPanel.api.chat_open(open, text)
	chat.open = open ~= false
	host:SelectControl(chat.open and controls.input or nil)
	if text then send(text) end
	return chat.open
end

function chatPanel.api.set_language(lang)
	if not Korean then error("Korean support did not load") end
	Korean.protectEditing()
	return Korean.set(lang == "ko") and "ko" or "en"
end

function chatPanel.api.chat_messages()
	return { messages = chat.messages, busy = chat.busy, status = chat.status }
end

return chatPanel
