-- Korean text for Path of Building.
--
-- PoB's renderer only has bitmap fonts with 128 ASCII glyphs; anything else is
-- drawn as "[U+XXXX]". This wraps DrawString / DrawStringWidth /
-- DrawStringCursorIndex: plain ASCII text goes straight to the original
-- functions, and text containing Hangul is laid out here, with the Korean glyphs
-- drawn as images from generated/hangul.png (see gen_hangul_font.py).

pcall(dofile, BRIDGE_DIR .. "/korean.lua") -- defines Korean (translation, off by default)
local Korean = Korean or { on = false }

local sheetInfo = dofile(BRIDGE_DIR .. "/generated/hangul.lua")
local sheet -- created on first use: images cannot be loaded before the renderer starts

local oDrawString, oDrawStringWidth, oCursorIndex = DrawString, DrawStringWidth, DrawStringCursorIndex
local oSetViewport = SetViewport

local cell, cols, glyphH = sheetInfo.cell, sheetInfo.cols, sheetInfo.glyphH
local sheetW, sheetH = sheetInfo.width, sheetInfo.height
local syllableAdv = sheetInfo.syllableAdvance
local other = sheetInfo.other
local GLYPH_SCALE = 1.1 -- Hangul reads small next to PoB's Latin glyphs at the same height

-- Colours of the ^0..^9 escape codes, as SimpleGraphic defines them
local digitColor = {
	[0] = { 0, 0, 0 }, { 1, 0, 0 }, { 0, 1, 0 }, { 0, 0, 1 }, { 1, 1, 0 },
	{ 1, 0, 1 }, { 0, 1, 1 }, { 1, 1, 1 }, { 0.7, 0.7, 0.7 }, { 0.4, 0.4, 0.4 },
}

-- Track the viewport so screen-relative alignment ("CENTER", "RIGHT") can be reproduced
local viewW
function SetViewport(...)
	-- pass the arguments through untouched: calling with none resets the viewport
	viewW = select(3, ...)
	return oSetViewport(...)
end
local function viewportWidth()
	if viewW then return viewW end
	local w = GetVirtualScreenSize()
	return w
end

-- Decode one UTF-8 character starting at byte i. Returns codepoint, next index.
local function decode(s, i)
	local c = s:byte(i)
	if c < 0x80 then return c, i + 1 end
	if c >= 0xF0 then
		local b, c3, d = s:byte(i + 1, i + 3)
		if not d then return 0xFFFD, #s + 1 end
		return (c - 0xF0) * 262144 + (b - 0x80) * 4096 + (c3 - 0x80) * 64 + (d - 0x80), i + 4
	elseif c >= 0xE0 then
		local b, c3 = s:byte(i + 1, i + 2)
		if not c3 then return 0xFFFD, #s + 1 end
		return (c - 0xE0) * 4096 + (b - 0x80) * 64 + (c3 - 0x80), i + 3
	elseif c >= 0xC0 then
		local b = s:byte(i + 1)
		if not b then return 0xFFFD, #s + 1 end
		return (c - 0xC0) * 64 + (b - 0x80), i + 2
	end
	return 0xFFFD, i + 1
end

-- Sheet cell and advance (at glyphH) for a codepoint, or nil if we cannot draw it
local function glyph(cp)
	if cp >= 0xAC00 and cp <= 0xD7A3 then return cp - 0xAC00, syllableAdv end
	local o = other[cp]
	if o then return o[1], o[2] end
end

-- Split one line into runs: { text = "ascii" } | { cp = idx, adv = n } | { color = {r,g,b} }
-- Each run also records the byte index where it starts, for cursor lookups.
local cacheCount, cacheStore = 0, {}
local function parseLine(line)
	local hit = cacheStore[line]
	if hit then return hit end
	local runs, n = {}, 0
	local i, len, asciiStart = 1, #line, nil
	local function flush(upTo)
		if asciiStart then
			n = n + 1
			runs[n] = { text = line:sub(asciiStart, upTo), at = asciiStart }
			asciiStart = nil
		end
	end
	while i <= len do
		local c = line:byte(i)
		if c == 94 then -- '^' colour escape
			local nxt = line:byte(i + 1)
			if nxt and nxt >= 48 and nxt <= 57 then
				flush(i - 1)
				n = n + 1
				runs[n] = { color = digitColor[nxt - 48], at = i }
				i = i + 2
			elseif nxt == 120 and line:find("^%x%x%x%x%x%x", i + 2) then
				flush(i - 1)
				local hex = line:sub(i + 2, i + 7)
				n = n + 1
				runs[n] = { at = i, color = {
					tonumber(hex:sub(1, 2), 16) / 255, tonumber(hex:sub(3, 4), 16) / 255, tonumber(hex:sub(5, 6), 16) / 255 } }
				i = i + 8
			else
				asciiStart = asciiStart or i
				i = i + 1
			end
		elseif c < 0x80 then
			asciiStart = asciiStart or i
			i = i + 1
		else
			local cp, nxt = decode(line, i)
			local idx, adv = glyph(cp)
			if idx then
				flush(i - 1)
				n = n + 1
				runs[n] = { cell = idx, adv = adv, at = i, size = nxt - i }
			else
				-- unknown character: let the original renderer show its placeholder
				flush(i - 1)
				n = n + 1
				runs[n] = { text = line:sub(i, nxt - 1), at = i }
			end
			i = nxt
		end
	end
	flush(len)
	if cacheCount > 4000 then cacheStore, cacheCount = {}, 0 end
	cacheStore[line] = runs
	cacheCount = cacheCount + 1
	return runs
end

local function runWidth(run, height, font)
	if run.text then return oDrawStringWidth(height, font, run.text) end
	if run.cell then return run.adv * height * GLYPH_SCALE / glyphH end
	return 0
end

local function lineWidth(runs, height, font)
	local w = 0
	for i = 1, #runs do w = w + runWidth(runs[i], height, font) end
	return w
end

local function hasWide(text)
	return type(text) == "string" and text:find("[\128-\255]") ~= nil
end

function DrawStringWidth(...)
	local height, font, text = ...
	if Korean.on and Korean.wants(text) then
		local t = Korean.tr(text)
		if t ~= text then
			if not hasWide(t) then return oDrawStringWidth(height, font, t) end
			text = t
		end
	end
	if not hasWide(text) then return oDrawStringWidth(...) end
	local widest = 0
	for line in (text .. "\n"):gmatch("([^\n]*)\n") do
		local w = lineWidth(parseLine(line), height, font)
		if w > widest then widest = w end
	end
	return widest
end

function DrawString(...)
	local left, top, align, height, font, text = ...
	if Korean.on and Korean.wants(text) then
		local t = Korean.tr(text)
		if t ~= text then
			if not hasWide(t) then return oDrawString(left, top, align, height, font, t) end
			text = t
		end
	end
	if not hasWide(text) then return oDrawString(...) end
	local r, g, b, a = GetDrawColor()
	r, g, b, a = r or 1, g or 1, b or 1, a or 1
	if not sheet then
		sheet = NewImageHandle()
		sheet:Load(BRIDGE_DIR .. "/generated/hangul.png")
	end
	if Korean.fitWidth and align == "RIGHT_X" then
		-- a label column of fixed width: shrink text that would not fit
		local w = DrawStringWidth(height, font, text)
		if w > Korean.fitWidth then
			local smaller = math.max(math.floor(height * Korean.fitWidth / w), 11)
			top = top + math.floor((height - smaller) / 2)
			height = smaller
		end
	end
	local scale = height * GLYPH_SCALE / glyphH
	local size = cell * scale
	local lift = height * (GLYPH_SCALE - 1) / 2 -- keeps the enlarged glyph centred on the line
	local y = top
	for line in (text .. "\n"):gmatch("([^\n]*)\n") do
		local runs = parseLine(line)
		local x = left
		if align ~= "LEFT" then
			local w = lineWidth(runs, height, font)
			if align == "CENTER" then x = math.floor((viewportWidth() - w) / 2 + left)
			elseif align == "RIGHT" then x = math.floor(viewportWidth() - w - left)
			elseif align == "CENTER_X" then x = math.floor(left - w / 2)
			elseif align == "RIGHT_X" then x = math.floor(left - w)
			end
		end
		for i = 1, #runs do
			local run = runs[i]
			if run.color then
				r, g, b = run.color[1], run.color[2], run.color[3]
				SetDrawColor(r, g, b, a)
			elseif run.text then
				SetDrawColor(r, g, b, a)
				oDrawString(x, y, "LEFT", height, font, run.text)
				x = x + oDrawStringWidth(height, font, run.text)
			else
				local cx, cy = (run.cell % cols) * cell, math.floor(run.cell / cols) * cell
				SetDrawColor(r, g, b, a)
				-- the glyph sits 1px inside its cell; keep that offset when scaling
				DrawImage(sheet, x - scale, y - scale - lift, size, size,
					cx / sheetW, cy / sheetH, (cx + cell) / sheetW, (cy + cell) / sheetH)
				x = x + run.adv * scale
			end
		end
		y = y + height
	end
	SetDrawColor(r, g, b, a)
end

function DrawStringCursorIndex(...)
	local height, font, text, cursorX, cursorY = ...
	if not hasWide(text) then return oCursorIndex(...) end
	local lineNo, offset, target = 0, 0, math.max(0, math.floor(cursorY / height))
	local lastStart, lastLine = 0, ""
	for line in (text .. "\n"):gmatch("([^\n]*)\n") do
		lastStart, lastLine = offset, line
		if lineNo == target then break end
		lineNo = lineNo + 1
		offset = offset + #line + 1
	end
	local x = 0
	for _, run in ipairs(parseLine(lastLine)) do
		if run.cell then
			local w = run.adv * height * GLYPH_SCALE / glyphH
			if cursorX < x + w / 2 then return lastStart + run.at end
			x = x + w
		elseif run.text then
			local w = oDrawStringWidth(height, font, run.text)
			if cursorX < x + w then
				return lastStart + run.at + oCursorIndex(height, font, run.text, cursorX - x, 0) - 1
			end
			x = x + w
		end
	end
	return lastStart + #lastLine + 1
end
