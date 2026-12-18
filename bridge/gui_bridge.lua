-- Runs inside the real Path of Building window.
-- Starts PoB normally, then listens on a localhost socket so the MCP server can
-- read and edit the build that is open on screen.
--
-- Loaded by pob/src/BridgeLaunch.lua, which defines BRIDGE_DIR and BRIDGE_STATE_FILE.

local bridgeDir = BRIDGE_DIR
local stateFile = BRIDGE_STATE_FILE

local server, token, helpersLoaded
local dkjson

local function startServer()
	local socket = require("socket")
	dkjson = require("dkjson")
	server = assert(socket.bind("127.0.0.1", 0))
	server:settimeout(0)
	local _, port = server:getsockname()
	math.randomseed(os.time() + math.floor(os.clock() * 1000000))
	local chars = {}
	for i = 1, 32 do chars[i] = string.format("%x", math.random(0, 15)) end
	token = table.concat(chars)
	local f = assert(io.open(stateFile, "w"))
	f:write(dkjson.encode({ port = port, token = token }))
	f:close()
end

-- What HeadlessWrapper provides, re-implemented for the live window ----------
function runCallback(name)
	-- helpers.lua asks for a frame after edits; in the window we recalculate in place
	-- and let the normal frame loop redraw.
	if name ~= "OnFrame" then return end
	local b = main.modes["BUILD"]
	if main.mode ~= "BUILD" or not b.buildFlag then return end
	wipeGlobalCache()
	b.outputRevision = b.outputRevision + 1
	b.buildFlag = false
	b.skillsTab:UpdateSocketGroups()
	b.calcsTab:BuildOutput()
	b:RefreshStatList()
	b.configTab.calcFunc, b.configTab.calcBase = b.calcsTab:GetMiscCalculator()
	b.modFlag = true -- shows the build as having unsaved changes
	if b.skillsTab.displayGroup then
		pcall(b.skillsTab.SetDisplayGroup, b.skillsTab, b.skillsTab.displayGroup)
	end
end

local function inBuild()
	return main.mode == "BUILD" and not main.newMode and main.modes["BUILD"].calcsTab
		and main.modes["BUILD"].calcsTab.mainOutput ~= nil
end

local gui = {}

-- Problems inside the window are otherwise invisible; keep the latest of each kind.
local problems = {}
local function problem(kind, err)
	problems[kind] = tostring(err)
	ConPrintf("PoB bridge %s: %s", kind, tostring(err))
end

function gui.status()
	local b = main.modes["BUILD"]
	return {
		mode = main.mode,
		ready = inBuild() and true or false,
		buildName = inBuild() and b.buildName or nil,
		unsaved = inBuild() and b.unsaved or false,
		revision = inBuild() and b.outputRevision or nil,
		problems = next(problems) and problems or nil,
	}
end

-- Mode switches only take effect on the next frame, so these return immediately
-- and the caller polls gui.status until ready.
function gui.open_xml(xml, name, discardUnsaved)
	if inBuild() and main.modes["BUILD"].unsaved and not discardUnsaved then
		return { error = "The build open in PoB has unsaved changes. Save it in PoB first, or pass discard_unsaved=true." }
	end
	main:SetMode("BUILD", false, name or "Imported build", xml)
	return { deferred = true }
end

function gui.open_new(discardUnsaved)
	if inBuild() and main.modes["BUILD"].unsaved and not discardUnsaved then
		return { error = "The build open in PoB has unsaved changes. Save it in PoB first, or pass discard_unsaved=true." }
	end
	main:SetMode("BUILD", false, "Unnamed build")
	return { deferred = true }
end

local function handle(line)
	local req = dkjson.decode(line)
	if type(req) ~= "table" or req.token ~= token then
		return { ok = false, error = "bad token" }
	end
	if not helpersLoaded then
		dofile(bridgeDir .. "/helpers.lua")
		helpersLoaded = true
	end
	local args = dkjson.decode(req.args or "[]") or {}
	if gui[req.fn] then
		local ok, res = pcall(gui[req.fn], unpack(args, 1, req.argc or #args))
		if not ok then return { ok = false, error = tostring(res) } end
		return { ok = true, result = dkjson.encode(res) }
	end
	if not inBuild() then
		return { ok = false, error = "PoB is not showing a build (it is on the build list or still loading). Open or create a build first." }
	end
	build = main.modes["BUILD"]
	__bridge_args, __bridge_argc = req.args or "[]", req.argc
	local ok, res = pcall(bridge.__dispatch, req.fn)
	if not ok then return { ok = false, error = tostring(res) } end
	return { ok = true, result = res }
end

local function poll()
	if not server then return end
	for _ = 1, 8 do -- at most a few requests per frame
		local client = server:accept()
		if not client then return end
		client:settimeout(5)
		local line = client:receive("*l")
		if line then
			local ok, reply = pcall(handle, line)
			if not ok then reply = { ok = false, error = tostring(reply) } end
			client:send(dkjson.encode(reply) .. "\n")
		end
		client:close()
	end
end

-- Korean text support has to be in place before PoB builds its screens
local hangulOk, hangulErr = pcall(dofile, bridgeDir .. "/hangul_text.lua")

-- Our copy of PoB is laid out like its source tree, so PoB runs in "developer mode". That is
-- wanted (its own updater stays off, ours does the job), but the warning about it is not
-- meant for the people using this: drop that one notice. The label is hidden further down.
do
	local origLoadModule = LoadModule
	function LoadModule(name, ...)
		local ret = { origLoadModule(name, ...) } -- a module can return several values
		local mod = ret[1]
		if name == "Modules/ToastNotification" and type(mod) == "table" and mod.Add then
			local add = mod.Add
			function mod:Add(message, ...)
				if type(message) == "string" and message:find("Developer Mode active", 1, true) then return end
				return add(self, message, ...)
			end
		end
		return unpack(ret, 1, table.maxn(ret))
	end
end

-- Start PoB exactly as it normally starts, then hook its frame loop ----------
dofile("Launch.lua")
if not hangulOk then problem("korean text", hangulErr) end

local chatPanel, chatTried
local function loadChatPanel()
	chatTried = true
	if main.controls and main.controls.devMode then
		main.controls.devMode.shown = function() return false end
	end
	local ok, res = pcall(dofile, bridgeDir .. "/ai_panel.lua")
	if ok then
		chatPanel = res
		for name, fn in pairs(chatPanel.api) do gui[name] = fn end
	else
		problem("ai panel load", res)
	end
end

local origFrame, origExit = launch.OnFrame, launch.OnExit
function launch:OnFrame(...)
	if main and main.modes and not self.promptMsg then
		if not chatTried then loadChatPanel() end
		if chatPanel then
			local ok, err = pcall(chatPanel.frameInput)
			if not ok then problem("ai panel input", err) end
		end
		if server == nil then
			local ok, err = pcall(startServer)
			if not ok then
				ConPrintf("PoB bridge failed to start: %s", tostring(err))
				server = false
			end
		end
		if server then
			local ok, err = pcall(poll)
			if not ok then problem("socket", err) end
		end
	end
	origFrame(self, ...)
	-- drawn last so it sits on top of PoB's own screen
	if chatPanel and main and main.modes and not self.promptMsg then
		local ok, err = pcall(chatPanel.draw)
		if not ok then problem("ai panel draw", err) end
	end
	if bridgeOverlay then
		local ok, err = pcall(bridgeOverlay)
		if not ok then problem("overlay", err) end
	end
end
function launch:OnExit(...)
	os.remove(stateFile)
	return origExit(self, ...)
end
