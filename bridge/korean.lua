-- Korean mode: translates the text PoB is about to draw.
--
-- hangul_text.lua calls Korean.tr(text) for every string when Korean.on is set.
-- Wording of the game itself (generated/ko.lua, built on this PC by gen_korean.py
-- from the official English and Korean game data) is used wherever it exists.
-- Text that only PoB has comes from hand tables written with the game's terms:
-- ko_ui.lua (main labels), ko_ui_extra.lua (settings, calculations, help text; never
-- overrides the game's wording) and ko_ui_fmt.lua (messages with inserted values).

Korean = { on = false, quiet = 0, editing = 0, ready = false }

local exact, tmpl, ui, more = {}, {}, {}, {}
local affixFirst, affixLast = {}, {} -- official names of item prefixes / suffixes
local fmtByStart, fmtAny = {}, {} -- message patterns, by first character / starting with a value
local settingsFile = BRIDGE_DIR .. "/generated/language.txt"

-- "Error saving '%s': %s" -> Lua pattern; the Korean side names the values {1}, {2}, ...
local function addFormat(en, ko)
	local enLines, koLines = {}, {}
	for line in (en .. "\n"):gmatch("([^\n]*)\n") do enLines[#enLines + 1] = line end
	for line in (ko .. "\n"):gmatch("([^\n]*)\n") do koLines[#koLines + 1] = line end
	if #enLines ~= #koLines then return end
	local index = 0 -- values are numbered through the whole message
	for n = 1, #enLines do
		local line = enLines[n]:match("^%s*(.-)[%s:]*$")
		local koLine = koLines[n]:match("^%s*(.-)[%s:]*$")
		local pat, names, pos, start = { "^" }, {}, 1, nil
		while pos <= #line do
			local c = line:sub(pos, pos)
			local spec = c == "%" and line:match("^%%[%-%+0-9%.]*([sdfig])", pos)
			if c == "%" and line:sub(pos + 1, pos + 1) == "%" then
				pat[#pat + 1] = "%%"
				pos = pos + 2
			elseif spec then
				index = index + 1
				names[#names + 1] = index
				pat[#pat + 1] = spec == "s" and "(.-)" or (spec == "f" or spec == "g") and "([%+%-]?[%d%.,]+)" or "([%+%-]?%d+)"
				pos = pos + #line:match("^%%[%-%+0-9%.]*[sdfig]", pos)
				if start == nil then start = false end
			else
				if start == nil then start = c end
				pat[#pat + 1] = c:gsub("[%^%$%(%)%%%.%[%]%*%+%-%?]", "%%%0")
				pos = pos + 1
			end
		end
		local usable = #names > 0 and line:find("%a%a") ~= nil
		for name in koLine:gmatch("{(%d+)}") do
			local found = false
			for _, have in ipairs(names) do found = found or have == tonumber(name) end
			usable = usable and found -- a value from another line cannot be shown here
		end
		if usable then
			pat[#pat + 1] = "$"
			local entry = { table.concat(pat), koLine, names, #line - 4 * #names }
			if start then
				fmtByStart[start] = fmtByStart[start] or {}
				table.insert(fmtByStart[start], entry)
			else
				fmtAny[#fmtAny + 1] = entry
			end
		elseif #names == 0 and line ~= "" and koLine ~= "" and not ui[line] then
			more[line] = more[line] or koLine -- a line of the message without values
		end
	end
end

local function load()
	if Korean.ready then return true end
	local okUi, resUi = pcall(dofile, BRIDGE_DIR .. "/ko_ui.lua")
	local okMore, resMore = pcall(dofile, BRIDGE_DIR .. "/ko_ui_extra.lua") -- settings, calculations, help text
	local okFmt, resFmt = pcall(dofile, BRIDGE_DIR .. "/ko_ui_fmt.lua") -- messages with inserted values
	local ok, res = pcall(dofile, BRIDGE_DIR .. "/generated/ko.lua")
	if ok and res then
		exact, tmpl = res.exact, res.tmpl
		affixFirst, affixLast = res.prefix or {}, res.suffix or {}
	end
	local function numbered(en, ko)
		local holes = select(2, en:gsub("#", ""))
		if holes > 0 and holes == select(2, ko:gsub("#", "")) and not tmpl[en] then
			-- interface lines with numbers: every "#" stands for a value
			-- (labels such as "# of Totems" keep their literal "#" through the exact tables)
			tmpl[en] = { ko, string.rep("v", holes) }
		end
	end
	if okUi then
		for en, ko in pairs(resUi) do
			ui[en] = ko
			numbered(en, ko)
		end
	end
	if okMore then
		for en, ko in pairs(resMore) do
			if ui[en] == nil then
				if ko:sub(-1) == ":" and en:sub(-1) ~= ":" then ko = ko:sub(1, -2) end -- the colon is added back when drawn
				more[en] = ko
				numbered(en, ko)
			end
		end
	end
	-- Text of several lines is drawn one line at a time: pair the lines up as well
	local function byLine(en, ko)
		if not en:find("\n", 1, true) then return end
		local enLines, koLines = {}, {}
		for line in (en .. "\n"):gmatch("([^\n]*)\n") do enLines[#enLines + 1] = line end
		for line in (ko .. "\n"):gmatch("([^\n]*)\n") do koLines[#koLines + 1] = line end
		if #enLines ~= #koLines then return end
		for i = 1, #enLines do
			local a, b = enLines[i]:match("^%s*(.-)[%s:]*$"), koLines[i]:match("^%s*(.-)[%s:]*$")
			if a ~= "" and b ~= "" and a:find("%a") and not ui[a] and not more[a] then more[a] = b end
		end
	end
	if okUi then for en, ko in pairs(resUi) do byLine(en, ko) end end
	if okMore then for en, ko in pairs(resMore) do byLine(en, ko) end end
	if okFmt then
		for en, ko in pairs(resFmt) do addFormat(en, ko) end
		-- the most specific wording first: "Equipping this item in %s ..." before "%s %s ..."
		local function specific(a, b) return a[4] > b[4] end
		for _, list in pairs(fmtByStart) do table.sort(list, specific) end
		table.sort(fmtAny, specific)
	end
	Korean.ready = okUi or ok
	Korean.hasGameData = ok and res and true or false
	return Korean.ready
end

-- Replace every number (or "(a-b)" range) with "#" and collect what was there.
local RANGE = "%(%-?%d+%.?%d*%-%-?%d+%.?%d*%)"
local function normalize(s)
	local vals, out, n, pos = {}, {}, 0, 1
	while true do
		local a1, a2 = s:find(RANGE, pos)
		local b1, b2 = s:find("%d+%.?%d*", pos)
		if not b1 then break end
		local s1, s2
		if a1 and a1 < b1 then
			s1, s2 = a1, a2
		else
			s1, s2 = b1, b2
			if s:sub(s2, s2) == "." then s2 = s2 - 1 end -- a full stop, not a decimal point
			-- thousands separators: "12,507,099" is one value
			while s:find("^,%d%d%d", s2 + 1) and not s:find("^%d", s2 + 5) do
				s2 = s2 + 4
				if s:find("^%.%d+", s2 + 1) then s2 = select(2, s:find("^%.%d+", s2 + 1)) end
			end
		end
		n = n + 1
		vals[n] = s:sub(s1, s2)
		out[#out + 1] = s:sub(pos, s1 - 1)
		out[#out + 1] = "#"
		pos = s2 + 1
	end
	if n == 0 then return nil end
	out[#out + 1] = s:sub(pos)
	return table.concat(out), vals
end

-- A known name or line, as it is: the main labels, then the game's wording, then the other hand tables.
local function known(text)
	return ui[text] or exact[text] or more[text]
end

-- Magic item names: "Healthy Coral Ring of the Brute" -> "건강한 산호 반지 - 짐승", the order
-- the Korean client uses. Only when the base and every affix are official names.
local function magicName(core)
	if #core > 90 or not core:find(" ", 1, true) then return nil end
	local head, tail = core, nil
	local from = 1
	while true do
		local at = core:find(" of ", from, true)
		if not at then break end
		local hit = affixLast[core:sub(at + 1)]
		if hit then head, tail = core:sub(1, at - 1), hit break end
		from = at + 1
	end
	local base = exact[head]
	if base then return tail and (base .. " " .. tail) or nil end
	-- a prefix of one to three words in front of the base
	local at = 0
	for _ = 1, 3 do
		at = head:find(" ", at + 1, true)
		if not at then break end
		local first, rest = affixFirst[head:sub(1, at - 1)], exact[head:sub(at + 1)]
		if first and rest then return first .. " " .. rest .. (tail and (" " .. tail) or "") end
	end
	return nil
end

local lookup

-- Messages with inserted values ("Error saving 'x': y")
local function lookupFormat(core, translateValue)
	local function try(list)
		for i = 1, list and #list or 0 do
			local entry = list[i]
			local caps = { core:match(entry[1]) }
			if caps[1] then
				local byName = {}
				for n, name in ipairs(entry[3]) do byName[name] = caps[n] end
				return (entry[2]:gsub("{(%d+)}", function(name)
					local value = byName[tonumber(name)] or ""
					return value:find("%a") and translateValue(value) or value
				end))
			end
		end
	end
	return try(fmtByStart[core:sub(1, 1)]) or try(fmtAny)
end

lookup = function(core, nested)
	local hit = ui[core] or exact[core]
	if hit then return hit end
	local key, vals = normalize(core)
	local entry = key and tmpl[key]
	if entry and #entry[2] == #vals and entry[4] then
		-- numbers that are part of the wording must be the ones this line was written for
		local want, at = entry[4] .. ",", 1
		for i = 1, #vals do
			if entry[2]:sub(i, i) ~= "v" then
				if want:sub(at, at + #vals[i]) ~= vals[i] .. "," then entry = nil break end
				at = at + #vals[i] + 1
			end
		end
	end
	if not entry or #entry[2] ~= #vals then
		if more[core] then return more[core] end
		-- "Label: value" where only the label is known
		local label, rest = core:match("^([^:]+)(: .+)$")
		local name = label and known(label)
		if name then
			local value = rest:sub(3)
			return name .. ": " .. (nested ~= true and value:find("%a") and lookup(value, true) or value)
		end
		-- "Name, Base type" and other comma separated names
		if nested ~= true and core:find(", ", 1, true) then
			local parts, any = {}, false
			for part in (core .. ", "):gmatch("(.-), ") do
				local hit = known(part) or (part:find("%d") and lookup(part, true)) or nil
				any = any or hit ~= nil
				parts[#parts + 1] = hit or part
			end
			if any then return table.concat(parts, ", ") end
		end
		-- stat comparison lines: "-369.7 Average Damage (-12.4%)", "+1.2% Crit Chance"
		local amount, what, share = core:match("^([%+%-][%d,%.]+%%?) (.-)( %([%+%-][%d,%.]+%%%))$")
		if not amount then amount, what, share = core:match("^([%+%-][%d,%.]+%%?) (.+)$") end
		local stat = what and known(what)
		if stat then return amount .. " " .. stat .. (share or "") end
		local magic = magicName(core)
		if magic then return magic end
		if nested ~= true then
			return lookupFormat(core, function(value) return lookup(value, true) or value end)
		end
		return nil
	end
	local mask = entry[2]
	local filled = {}
	for i = 1, #vals do
		if mask:sub(i, i) == "v" then filled[#filled + 1] = vals[i] end
	end
	local used, order = 0, entry[3] -- order: which value each Korean "#" shows, when not left to right
	if order == "" then order = nil end
	return (entry[1]:gsub("#", function()
		used = used + 1
		local from = order and tonumber(order:sub(used, used)) or used
		return filled[from] or "#"
	end))
end

local segCache, segCount = {}, 0
local function translateSegment(seg)
	local cached = segCache[seg]
	if cached ~= nil then return cached or seg end
	local result = false
	if #seg < 1500 and seg:find("%a") and not seg:find("[\128-\255]") then
		-- keep surrounding spaces and a trailing colon out of the lookup
		local lead, core, trail = seg:match("^(%s*)(.-)([%s:]*)$")
		if core ~= "" then
			local hit = lookup(core)
			if hit then result = lead .. hit .. trail end
		end
	end
	if segCount > 30000 then segCache, segCount = {}, 0 end
	segCache[seg] = result
	segCount = segCount + 1
	return result or seg
end

-- Translate the plain-text pieces between colour codes and line breaks.
local function translatePieces(text)
	local out, pos, len, changed = {}, 1, #text, false
	local segStart = 1
	local function flush(upTo)
		if upTo >= segStart then
			local seg = text:sub(segStart, upTo)
			local t = translateSegment(seg)
			if t ~= seg then changed = true end
			out[#out + 1] = t
		end
	end
	while pos <= len do
		local c = text:byte(pos)
		if c == 10 then -- newline
			flush(pos - 1)
			out[#out + 1] = "\n"
			pos = pos + 1
			segStart = pos
		elseif c == 94 then -- '^' colour escape
			local nxt = text:byte(pos + 1)
			local size = (nxt and nxt >= 48 and nxt <= 57) and 2 or (nxt == 120 and text:find("^%x%x%x%x%x%x", pos + 2)) and 8 or nil
			if size then
				flush(pos - 1)
				out[#out + 1] = text:sub(pos, pos + size - 1)
				pos = pos + size
				segStart = pos
			else
				pos = pos + 1
			end
		else
			pos = pos + 1
		end
	end
	flush(len)
	return changed and table.concat(out) or text
end

local textCache, textCount = {}, 0
function Korean.tr(text)
	local cached = textCache[text]
	if cached ~= nil then return cached or text end
	local result = false
	if text:find("^", 1, true) then
		-- lines whose colours sit inside the sentence are stored whole in the interface table
		local parts, changed = {}, false
		for line in (text .. "\n"):gmatch("([^\n]*)\n") do
			local lead, core, trail = line:match("^(%s*)(.-)([%s:]*)$")
			local hit = core ~= "" and (ui[core] or more[core])
			if not hit and core ~= "" then
				-- the same line behind a leading colour code ("^7Enemy ^x..Fire Resistance")
				local code, rest = core:match("^(%^%d)(.+)$")
				if not code then code, rest = core:match("^(%^x%x%x%x%x%x%x)(.+)$") end
				local plain = code and (ui[rest] or (not exact[rest] and more[rest]))
				if plain then hit = code .. plain end
				-- a message with values whose colours sit inside the sentence
				if not hit and #core < 600 and not core:find("[\128-\255]") then
					hit = lookupFormat(core, translatePieces)
				end
			end
			local done = hit and (lead .. hit .. trail) or translatePieces(line)
			if done ~= line then changed = true end
			parts[#parts + 1] = done
		end
		if changed then result = table.concat(parts, "\n") end
	else
		local done = translatePieces(text)
		if done ~= text then result = done end
	end
	if textCount > 30000 then textCache, textCount = {}, 0 end
	textCache[text] = result
	textCount = textCount + 1
	return result or text
end

-- Should this string be translated right now? Inside a text box only its
-- label (ending in a colon) is; what the user typed is left alone.
function Korean.wants(text)
	if not Korean.on or Korean.quiet ~= 0 or type(text) ~= "string" then return false end
	return Korean.editing == 0 or text:find(":%s*$") ~= nil
end

function Korean.set(on, keepChoice)
	if on and not load() then return false end
	Korean.on = on and true or false
	if keepChoice then return Korean.on end   -- Easy PoB: use the dictionary without changing what the PoB window opens in
	local f = io.open(settingsFile, "w")
	if f then
		f:write(Korean.on and "ko" or "en")
		f:close()
	end
	return Korean.on
end

function Korean.toggle()
	return Korean.set(not Korean.on)
end

-- Text the user is typing must be shown as typed.
function Korean.protectEditing()
	local class = common and common.classes and common.classes["EditControl"]
	if not class or class.__koreanWrapped then return end
	local draw = class.Draw
	class.Draw = function(...)
		Korean.editing = Korean.editing + 1
		local ok, err = pcall(draw, ...)
		Korean.editing = Korean.editing - 1
		if not ok then error(err, 0) end
	end
	class.__koreanWrapped = true
end

-- Long text (gem descriptions, wide tooltips) is cut into lines by PoB before it
-- is drawn; translate it while it is still one sentence.
function Korean.hookWrapping()
	if not main or not main.WrapString or main.__koreanWrap then return end
	local wrap = main.WrapString
	main.WrapString = function(self, str, ...)
		if Korean.on and Korean.quiet == 0 and Korean.editing == 0 and type(str) == "string" then
			str = Korean.tr(str)
		end
		return wrap(self, str, ...)
	end
	main.__koreanWrap = true
end

-- Labels of the Calcs tab sit right-aligned in a 132 pixel column; Korean labels that
-- are wider are drawn a little smaller instead of running out of the box.
function Korean.fitLabels()
	local class = common and common.classes and common.classes["CalcSectionControl"]
	if not class or class.__koreanFit then return end
	local draw = class.Draw
	class.Draw = function(...)
		Korean.fitWidth = 128
		local ok, err = pcall(draw, ...)
		Korean.fitWidth = nil
		if not ok then error(err, 0) end
	end
	class.__koreanFit = true
end

-- Start in the language used last time
do
	local f = io.open(settingsFile, "r")
	if f then
		local saved = f:read("*l")
		f:close()
		if saved == "ko" and load() then Korean.on = true end
	end
end
