-- Helpers exposed to the Python bridge. Every function takes JSON-decoded args
-- and returns a plain table that is JSON-encoded on the way out.
local dkjson = require "dkjson"
local t_insert = table.insert

bridge = {}

function bridge.__dispatch(name)
	local fn = bridge[name]
	if not fn then error("unknown bridge function: " .. tostring(name)) end
	local args = dkjson.decode(__bridge_args or "[]") or {}
	local result = fn(unpack(args, 1, __bridge_argc or #args))
	if result == nil then return "null" end
	return dkjson.encode(result)
end

local function strip(s)
	-- Remove PoB colour codes (^7, ^xRRGGBB)
	return (tostring(s):gsub("%^x%x%x%x%x%x%x", ""):gsub("%^%d", ""))
end

local function num(v)
	-- JSON can't carry inf/nan
	if type(v) ~= "number" then return v end
	if v ~= v then return nil end
	if v == math.huge then return 1e308 end
	if v == -math.huge then return -1e308 end
	return v
end

local function recalc()
	build.buildFlag = true
	runCallback("OnFrame")
end
bridge.recalc = function() recalc() return true end

-- Stats shown in PoB's sidebar, in the same order and with the same labels.
function bridge.stats()
	local out = build.calcsTab.mainOutput
	local list = {}
	for _, sd in ipairs(build.displayStats) do
		if sd.stat and sd.label then
			local v = out[sd.stat]
			if sd.childStat and type(v) == "table" then v = v[sd.childStat] end
			if type(v) == "number" and v ~= 0 and (not sd.condFunc or sd.condFunc(v, out)) then
				t_insert(list, { stat = sd.stat, label = strip(sd.label), value = num(v) })
			end
		end
	end
	return list
end

-- Any raw values from the calculation output, by key.
function bridge.output(keys)
	local out = build.calcsTab.mainOutput
	local res = {}
	for _, k in ipairs(keys) do
		local v = out[k]
		if type(v) == "number" or type(v) == "string" or type(v) == "boolean" then res[k] = num(v) end
	end
	return res
end

function bridge.output_keys(pattern)
	local res = {}
	for k, v in pairs(build.calcsTab.mainOutput) do
		if type(v) == "number" and (not pattern or k:lower():find(pattern:lower(), 1, true)) then
			res[k] = num(v)
		end
	end
	return res
end

function bridge.skills()
	local groups = {}
	for i, g in ipairs(build.skillsTab.socketGroupList) do
		local gems = {}
		for _, gem in ipairs(g.gemList) do
			t_insert(gems, {
				name = gem.nameSpec,
				level = gem.level,
				quality = gem.quality,
				enabled = gem.enabled,
				support = gem.gemData and gem.gemData.grantedEffect and gem.gemData.grantedEffect.support or false,
			})
		end
		t_insert(groups, {
			index = i,
			label = g.label ~= "" and g.label or nil,
			slot = g.slot,
			enabled = g.enabled,
			main = (i == build.mainSocketGroup),
			source = g.source and strip(g.source) or nil,
			gems = gems,
		})
	end
	return groups
end

function bridge.items()
	local res = {}
	for _, slot in ipairs(build.itemsTab.orderedSlots) do
		local item = build.itemsTab.items[slot.selItemId]
		if item then
			t_insert(res, {
				slot = slot.slotName,
				name = item.name,
				rarity = item.rarity,
				base = item.baseName,
				raw = item.raw,
			})
		end
	end
	return res
end

function bridge.tree()
	local spec = build.spec
	local keystones, notables, masteries, jewels = {}, {}, {}, {}
	local count = 0
	for _, node in pairs(spec.allocNodes) do
		count = count + 1
		if node.type == "Keystone" then t_insert(keystones, node.dn)
		elseif node.type == "Notable" then t_insert(notables, node.dn)
		elseif node.type == "Mastery" then t_insert(masteries, { name = node.dn, effect = node.sd and node.sd[1] })
		elseif node.type == "Socket" then t_insert(jewels, node.id)
		end
	end
	table.sort(keystones) table.sort(notables)
	local used, ascUsed = spec:CountAllocNodes()
	return {
		treeVersion = spec.treeVersion,
		class = spec.curClassName,
		ascendancy = spec.curAscendClassName,
		pointsUsed = used,
		ascendancyPointsUsed = ascUsed,
		allocatedNodes = count,
		keystones = keystones,
		notables = notables,
		masteries = masteries,
	}
end

function bridge.config()
	local res = {}
	for k, v in pairs(build.configTab.input) do
		if type(v) ~= "table" then res[k] = v end
	end
	return res
end

function bridge.set_config(key, value)
	build.configTab.input[key] = value
	build.configTab:BuildModList()
	recalc()
	return true
end

function bridge.info()
	local mainSkill = build.calcsTab.mainEnv and build.calcsTab.mainEnv.player.mainSkill
	return {
		name = build.buildName,
		level = build.characterLevel,
		class = build.spec.curClassName,
		ascendancy = build.spec.curAscendClassName,
		bandit = build.bandit,
		mainSocketGroup = build.mainSocketGroup,
		mainSkill = mainSkill and mainSkill.activeEffect.grantedEffect.name or nil,
		targetVersion = build.targetVersion,
	}
end

function bridge.set_main_group(index)
	build.mainSocketGroup = index
	recalc()
	return bridge.info()
end

function bridge.set_level(level)
	build.characterLevel = level
	build.characterLevelAutoMode = false
	recalc()
	return true
end

-- ---------------------------------------------------------------------------
-- What-if analysis (does not modify the loaded build)
-- ---------------------------------------------------------------------------
local COMPARE = { "CombinedDPS", "FullDPS", "TotalDPS", "TotalDot", "TotalEHP", "Life", "EnergyShield", "Mana",
	"Armour", "Evasion", "FireResist", "ColdResist", "LightningResist", "ChaosResist",
	"PhysicalMaximumHitTaken", "Str", "Dex", "Int" }

local function diff(base, new)
	local d = {}
	for _, k in ipairs(COMPARE) do
		local a, b = base[k] or 0, new[k] or 0
		if type(a) == "number" and type(b) == "number" and math.abs(b - a) > 1e-6 then
			d[k] = { from = num(a), to = num(b), pct = a ~= 0 and num((b - a) / math.abs(a) * 100) or nil }
		end
	end
	return d
end

local function findNode(name)
	local lname = name:lower()
	local best
	for _, node in pairs(build.spec.nodes) do
		if node.dn and node.dn:lower() == lname and not node.ascendancyName then
			-- prefer the closest copy when a name is duplicated
			if not best or (node.pathDist or 1000) < (best.pathDist or 1000) then best = node end
		end
	end
	if best then return best end
	for _, node in pairs(build.spec.nodes) do
		if node.dn and node.dn:lower() == lname then return node end
	end
end

local function nodeInfo(node)
	return {
		id = node.id, name = node.dn, type = node.type, allocated = node.alloc or false,
		pointsNeeded = (not node.alloc and node.pathDist and node.pathDist < 1000) and node.pathDist or nil,
		stats = node.sd,
	}
end

function bridge.find_nodes(query)
	local q, res = query:lower(), {}
	for _, node in pairs(build.spec.nodes) do
		if node.dn and node.type ~= "Mastery" and node.type ~= "ClassStart" then
			local hit = node.dn:lower():find(q, 1, true)
			if not hit and node.sd then
				for _, line in ipairs(node.sd) do
					if line:lower():find(q, 1, true) then hit = true break end
				end
			end
			if hit then t_insert(res, nodeInfo(node)) end
		end
		if #res >= 40 then break end
	end
	return res
end

-- Effect of allocating a node (including the path to reach it), or of removing an allocated one.
function bridge.node_impact(name)
	local node = findNode(name)
	if not node then return { error = "node not found: " .. name } end
	local calcFunc, base = build.calcsTab:GetMiscCalculator()
	local info = nodeInfo(node)
	if node.alloc then
		info.action = "remove"
		info.change = diff(base, calcFunc({ removeNodes = { [node] = true } }))
	else
		local add = {}
		for _, p in ipairs(node.path or { node }) do add[p] = true end
		info.action = "allocate"
		info.change = diff(base, calcFunc({ addNodes = add }))
	end
	return info
end

-- Rank unallocated notables/keystones within reach by gain per point for one output stat.
function bridge.best_nodes(stat, maxPoints, limit)
	stat, maxPoints, limit = stat or "CombinedDPS", maxPoints or 6, limit or 15
	local calcFunc, base = build.calcsTab:GetMiscCalculator()
	local baseVal = base[stat] or 0
	local res = {}
	for _, node in pairs(build.spec.nodes) do
		if not node.alloc and (node.type == "Notable" or node.type == "Keystone") and not node.ascendancyName
			and node.path and node.pathDist and node.pathDist <= maxPoints and node.modList then
			local add = {}
			for _, p in ipairs(node.path) do add[p] = true end
			local out = calcFunc({ addNodes = add }, false)
			local gain = (out[stat] or 0) - baseVal
			if gain > 0 then
				t_insert(res, {
					name = node.dn, type = node.type, points = node.pathDist,
					gain = num(gain), gainPct = baseVal ~= 0 and num(gain / baseVal * 100) or nil,
					gainPerPoint = num(gain / node.pathDist), stats = node.sd,
				})
			end
		end
	end
	table.sort(res, function(a, b) return a.gainPerPoint > b.gainPerPoint end)
	local top = {}
	for i = 1, math.min(limit, #res) do top[i] = res[i] end
	return { stat = stat, base = num(baseVal), candidates = top }
end

-- Rank allocated notables/keystones by how little the stat drops when removed (weakest first).
function bridge.weakest_nodes(stat, limit)
	stat, limit = stat or "CombinedDPS", limit or 15
	local calcFunc, base = build.calcsTab:GetMiscCalculator()
	local baseVal = base[stat] or 0
	local res = {}
	for _, node in pairs(build.spec.allocNodes) do
		if (node.type == "Notable" or node.type == "Keystone") and not node.ascendancyName then
			local out = calcFunc({ removeNodes = { [node] = true } }, false)
			local loss = baseVal - (out[stat] or 0)
			t_insert(res, { name = node.dn, type = node.type, loss = num(loss),
				lossPct = baseVal ~= 0 and num(loss / baseVal * 100) or nil, stats = node.sd })
		end
	end
	table.sort(res, function(a, b) return a.loss < b.loss end)
	local top = {}
	for i = 1, math.min(limit, #res) do top[i] = res[i] end
	return { stat = stat, base = num(baseVal), nodes = top }
end

-- Effect of putting an item (pasted in-game/PoB item text) into a slot.
function bridge.item_impact(itemText, slotName)
	local item = new("Item"):Item(itemText)
	if not item.base then return { error = "could not parse item text" } end
	item:BuildModList()
	slotName = slotName or item:GetPrimarySlot()
	local calcFunc, base = build.calcsTab:GetMiscCalculator()
	local out = calcFunc({ repSlotName = slotName, repItem = item })
	local cur = build.itemsTab.items[build.itemsTab.slots[slotName] and build.itemsTab.slots[slotName].selItemId]
	return { slot = slotName, newItem = item.name, replaces = cur and cur.name or nil, change = diff(base, out) }
end

-- Effect of emptying a slot: shows how much each item contributes.
function bridge.item_contributions()
	local calcFunc, base = build.calcsTab:GetMiscCalculator()
	local res = {}
	for _, slot in ipairs(build.itemsTab.orderedSlots) do
		local item = build.itemsTab.items[slot.selItemId]
		if item and not slot.slotName:find("Swap") then
			local out = calcFunc({ repSlotName = slot.slotName, repItem = nil }, false)
			local d = diff(base, out)
			t_insert(res, { slot = slot.slotName, item = item.name,
				dpsLossPct = d.CombinedDPS and d.CombinedDPS.pct and -d.CombinedDPS.pct or 0,
				ehpLossPct = d.TotalEHP and d.TotalEHP.pct and -d.TotalEHP.pct or 0,
				lifeLoss = d.Life and (d.Life.from - d.Life.to) or 0 })
		end
	end
	return res
end

-- ---------------------------------------------------------------------------
-- Edits (modify the loaded build)
-- ---------------------------------------------------------------------------
function bridge.alloc_node(name)
	local node = findNode(name)
	if not node then return { error = "node not found: " .. name } end
	if node.alloc then return { error = "already allocated" } end
	if not node.path then return { error = "node is not reachable" } end
	build.spec:AllocNode(node)
	build.spec:AddUndoState()
	recalc()
	return bridge.tree()
end

function bridge.dealloc_node(name)
	local node = findNode(name)
	if not node or not node.alloc then return { error = "node is not allocated: " .. name } end
	build.spec:DeallocNode(node) -- also drops nodes that depended on it
	build.spec:AddUndoState()
	recalc()
	return bridge.tree()
end

function bridge.equip_item(itemText, slotName)
	local item = new("Item"):Item(itemText)
	if not item.base then return { error = "could not parse item text" } end
	build.itemsTab:AddItem(item, true)
	slotName = slotName or item:GetPrimarySlot()
	local slot = build.itemsTab.slots[slotName]
	if not slot then return { error = "unknown slot: " .. tostring(slotName) } end
	slot:SetSelItemId(item.id)
	build.itemsTab:PopulateSlots()
	recalc()
	return { slot = slotName, item = item.name }
end

function bridge.config_options(query)
	local q, res = query and query:lower(), {}
	for _, opt in ipairs(require("Modules.ConfigOptions")) do
		if opt.var and opt.label then
			local label = strip(opt.label)
			if not q or opt.var:lower():find(q, 1, true) or label:lower():find(q, 1, true) then
				local values
				if opt.list then
					values = {}
					for _, e in ipairs(opt.list) do t_insert(values, e.val) end
				end
				t_insert(res, { var = opt.var, label = label, type = opt.type, values = values,
					current = build.configTab.input[opt.var] })
			end
		end
	end
	return res
end

function bridge.undo_tree()
	build.spec:Undo()
	recalc()
	return bridge.tree()
end

-- ===========================================================================
-- Full editing: skills / gems
-- ===========================================================================
local function calcNow()
	-- Fresh calculation of the current build state without touching the GUI state
	local calcFunc = build.calcsTab.calcs.getMiscCalculator(build)
	return calcFunc({}, false)
end

local function getGroup(index)
	local group = build.skillsTab.socketGroupList[index or build.mainSocketGroup]
	if not group then error("no socket group " .. tostring(index)) end
	return group
end

local function makeGem(name, level, quality)
	local err, gemData = build.skillsTab:FindSkillGem(name)
	if err then error(err) end
	return {
		nameSpec = gemData.name, gemId = gemData.id, skillId = gemData.grantedEffectId,
		level = level or gemData.naturalMaxLevel or 20, quality = quality or 0,
		enabled = true, enableGlobal1 = true, enableGlobal2 = true, count = 1,
	}
end

local function skillsChanged(group)
	if group then build.skillsTab:ProcessSocketGroup(group) end
	build.skillsTab:AddUndoState()
	recalc()
end

function bridge.find_gems(query, kind)
	local q, res = (query or ""):lower(), {}
	for _, g in pairs(build.data.gems) do
		local ge = g.grantedEffect
		if ge and not ge.hideFromGemList then
			local isSupport = ge.support or false
			if (kind ~= "support" or isSupport) and (kind ~= "active" or not isSupport)
				and (g.name:lower():find(q, 1, true) or (g.tagString or ""):lower():find(q, 1, true)) then
				t_insert(res, { name = g.name, support = isSupport, tags = g.tagString, maxLevel = g.naturalMaxLevel,
					str = g.reqStr, dex = g.reqDex, int = g.reqInt })
			end
		end
	end
	table.sort(res, function(a, b) return a.name < b.name end)
	local out = {}
	for i = 1, math.min(#res, 60) do out[i] = res[i] end
	return { total = #res, gems = out }
end

function bridge.add_group(opts)
	local group = { label = opts.label or "", slot = opts.slot, enabled = true, gemList = {} }
	for _, g in ipairs(opts.gems or {}) do
		t_insert(group.gemList, makeGem(g.name, g.level, g.quality))
	end
	t_insert(build.skillsTab.socketGroupList, group)
	local index = #build.skillsTab.socketGroupList
	if opts.main then build.mainSocketGroup = index end
	skillsChanged(group)
	return bridge.skills()[index]
end

function bridge.remove_group(index)
	getGroup(index)
	table.remove(build.skillsTab.socketGroupList, index)
	if build.mainSocketGroup > #build.skillsTab.socketGroupList then
		build.mainSocketGroup = math.max(1, #build.skillsTab.socketGroupList)
	elseif build.mainSocketGroup > index then
		build.mainSocketGroup = build.mainSocketGroup - 1
	end
	skillsChanged()
	return bridge.skills()
end

function bridge.set_group(index, fields)
	local group = getGroup(index)
	for _, k in ipairs({ "enabled", "label", "slot", "includeInFullDPS", "mainActiveSkill" }) do
		if fields[k] ~= nil then group[k] = fields[k] end
	end
	skillsChanged(group)
	return bridge.skills()[index]
end

function bridge.add_gem(index, name, level, quality)
	local group = getGroup(index)
	t_insert(group.gemList, makeGem(name, level, quality))
	skillsChanged(group)
	return bridge.skills()[index]
end

function bridge.replace_gem(index, gemIndex, name, level, quality)
	local group = getGroup(index)
	local old = group.gemList[gemIndex]
	if not old then return { error = "no such gem" } end
	group.gemList[gemIndex] = makeGem(name, level, quality or old.quality)
	skillsChanged(group)
	return bridge.skills()[index]
end

function bridge.remove_gem(index, gemIndex)
	local group = getGroup(index)
	if not group.gemList[gemIndex] then return { error = "no such gem" } end
	table.remove(group.gemList, gemIndex)
	skillsChanged(group)
	return bridge.skills()[index]
end

function bridge.set_gem(groupIndex, gemIndex, fields)
	local group = getGroup(groupIndex)
	local gem = group.gemList[gemIndex]
	if not gem then return { error = "no such gem" } end
	for _, k in ipairs({ "level", "quality", "enabled", "count", "enableGlobal1", "enableGlobal2" }) do
		if fields[k] ~= nil then gem[k] = fields[k] end
	end
	skillsChanged(group)
	return bridge.skills()[groupIndex]
end

-- Active skills inside the main group plus their selectable parts/stages.
function bridge.main_skill_options()
	local group = getGroup()
	local res = { group = build.mainSocketGroup, mainActiveSkill = group.mainActiveSkill or 1, skills = {} }
	for i, skill in ipairs(group.displaySkillList or {}) do
		local eff = skill.activeEffect
		local src = eff.srcInstance
		local parts
		if eff.grantedEffect.parts then
			parts = {}
			for p, part in ipairs(eff.grantedEffect.parts) do parts[p] = part.name end
		end
		t_insert(res.skills, { index = i, name = eff.grantedEffect.name, parts = parts,
			skillPart = src.skillPart, stageCount = src.skillStageCount, mineCount = src.skillMineCount,
			minion = src.skillMinion })
	end
	return res
end

function bridge.set_main_skill(opts)
	if opts.group then build.mainSocketGroup = opts.group end
	local group = getGroup()
	if opts.activeSkill then group.mainActiveSkill = opts.activeSkill end
	recalc()
	local skill = group.displaySkillList and group.displaySkillList[group.mainActiveSkill or 1]
	if skill then
		local src = skill.activeEffect.srcInstance
		if opts.skillPart then src.skillPart = opts.skillPart end
		if opts.stageCount then src.skillStageCount = opts.stageCount end
		if opts.mineCount then src.skillMineCount = opts.mineCount end
		if opts.minion then src.skillMinion = opts.minion end
		recalc()
	end
	return bridge.main_skill_options()
end

-- What-if: try every support gem in a group (added, or replacing one gem) and rank by a stat.
function bridge.best_supports(opts)
	opts = opts or {}
	local stat, limit = opts.stat or "CombinedDPS", opts.limit or 15
	local group = getGroup(opts.group)
	local saved = group.gemList
	local present = {}
	for _, g in ipairs(saved) do present[g.nameSpec] = true end
	local function try(gem)
		local list = {}
		for i, g in ipairs(saved) do list[i] = g end
		if opts.replace then list[opts.replace] = gem else t_insert(list, gem) end
		group.gemList = list
		build.skillsTab:ProcessSocketGroup(group)
		local ok, out = pcall(calcNow)
		return ok and out[stat] or nil
	end
	local baseVal = calcNow()[stat] or 0
	local res = {}
	for _, g in pairs(build.data.gems) do
		local ge = g.grantedEffect
		if ge and ge.support and not ge.hideFromGemList and not present[g.name]
			and (opts.includeAwakened ~= false or not g.name:find("^Awakened")) then
			local gem = makeGem(g.name, nil, opts.quality or 20)
			local v = try(gem)
			if v and v > baseVal then
				t_insert(res, { name = g.name, value = num(v), gainPct = baseVal ~= 0 and num((v - baseVal) / baseVal * 100) or nil })
			end
		end
	end
	group.gemList = saved
	build.skillsTab:ProcessSocketGroup(group)
	recalc()
	table.sort(res, function(a, b) return a.value > b.value end)
	local top = {}
	for i = 1, math.min(limit, #res) do top[i] = res[i] end
	return { stat = stat, base = num(baseVal), replacing = opts.replace and saved[opts.replace] and saved[opts.replace].nameSpec or nil, supports = top }
end

-- ===========================================================================
-- Full editing: passive tree
-- ===========================================================================
local function nodeById(id)
	local node = build.spec.nodes[tonumber(id)]
	if not node then error("no node with id " .. tostring(id)) end
	return node
end

function bridge.alloc_nodes(names)
	local done, failed = {}, {}
	for _, name in ipairs(names) do
		local node = type(name) == "number" and build.spec.nodes[name] or findNode(tostring(name))
		if node and not node.alloc and node.path then
			build.spec:AllocNode(node)
			t_insert(done, node.dn)
		else
			t_insert(failed, tostring(name))
		end
	end
	build.spec:AddUndoState()
	recalc()
	local used, ascUsed = build.spec:CountAllocNodes()
	return { allocated = done, failed = failed, pointsUsed = used, ascendancyPointsUsed = ascUsed }
end

function bridge.list_masteries(query, onlyReachable)
	local q, res = query and query:lower(), {}
	for id, node in pairs(build.spec.nodes) do
		if node.type == "Mastery" and node.masteryEffects and (not q or node.dn:lower():find(q, 1, true)) then
			local reachable = node.alloc or (node.pathDist and node.pathDist <= 1)
			if reachable or not onlyReachable then
				local options = {}
				for _, e in ipairs(node.masteryEffects) do
					t_insert(options, { effectId = e.effect, stats = e.stats })
				end
				t_insert(res, { nodeId = id, name = node.dn, allocated = node.alloc or false,
					selectedEffectId = build.spec.masterySelections[id],
					pointsNeeded = (not node.alloc and node.pathDist and node.pathDist < 1000) and node.pathDist or nil,
					options = options })
			end
		end
	end
	table.sort(res, function(a, b) return (a.pointsNeeded or 0) < (b.pointsNeeded or 0) end)
	local out = {}
	for i = 1, math.min(#res, 40) do out[i] = res[i] end
	return out
end

function bridge.set_mastery(nodeId, effectId)
	local spec = build.spec
	local node = nodeById(nodeId)
	if node.type ~= "Mastery" then return { error = "not a mastery node" } end
	local effect = spec.tree.masteryEffects[effectId]
	if not effect then return { error = "unknown effect id" } end
	for id, eid in pairs(spec.masterySelections) do
		if eid == effectId and id ~= node.id then return { error = "that effect is already selected on another mastery" } end
	end
	if not node.alloc and not node.path then return { error = "mastery is not reachable" } end
	node.sd = effect.sd
	node.allMasteryOptions = false
	spec.tree:ProcessStats(node)
	spec.masterySelections[node.id] = effect.id
	if not node.alloc then spec:AllocNode(node) end
	spec:AddUndoState()
	recalc()
	return { nodeId = node.id, name = node.dn, stats = effect.sd }
end

function bridge.dealloc_node_id(nodeId)
	local node = nodeById(nodeId)
	if not node.alloc then return { error = "not allocated" } end
	build.spec:DeallocNode(node)
	build.spec:AddUndoState()
	recalc()
	return bridge.tree()
end

function bridge.list_classes()
	local res = {}
	for id, class in pairs(build.spec.tree.classes) do
		local asc = {}
		for aid, a in pairs(class.classes) do
			if aid ~= 0 then t_insert(asc, a.name) end
		end
		t_insert(res, { class = class.name, ascendancies = asc })
	end
	return res
end

function bridge.set_class(className, ascendancy)
	local spec = build.spec
	local changed
	for id, class in pairs(spec.tree.classes) do
		if className and class.name:lower() == className:lower() and id ~= spec.curClassId then
			if not spec:IsClassConnected(id) then spec:ResetNodes() end
			spec:SelectClass(id)
			changed = true
		end
	end
	if className and not changed and spec.curClassName:lower() ~= className:lower() then
		return { error = "unknown class: " .. className }
	end
	if ascendancy then
		local found
		for aid, a in pairs(spec.curClass.classes) do
			if a.name:lower() == ascendancy:lower() then
				spec:SelectAscendClass(aid)
				found = true
			end
		end
		if not found then return { error = "unknown ascendancy for " .. spec.curClassName .. ": " .. ascendancy } end
	end
	spec:AddUndoState()
	recalc()
	return bridge.tree()
end

function bridge.reset_tree()
	build.spec:ResetNodes()
	build.spec:BuildAllDependsAndPaths()
	build.spec:AddUndoState()
	recalc()
	return bridge.tree()
end

function bridge.import_tree_url(url)
	local err = build.spec:DecodeURL(url)
	if err then return { error = err } end
	build.spec:AddUndoState()
	recalc()
	return bridge.tree()
end

function bridge.export_tree_url()
	return { url = build.spec:EncodeURL("https://www.pathofexile.com/passive-skill-tree/") }
end

function bridge.list_specs()
	local res = {}
	for i, spec in ipairs(build.treeTab.specList) do
		t_insert(res, { index = i, title = spec.title or "Default", treeVersion = spec.treeVersion,
			active = (i == build.treeTab.activeSpec) })
	end
	return res
end

function bridge.set_active_spec(index)
	build.treeTab:SetActiveSpec(index)
	recalc()
	return bridge.tree()
end

-- ===========================================================================
-- Full editing: items, jewels, flasks
-- ===========================================================================
function bridge.list_slots()
	local res = {}
	for _, slot in ipairs(build.itemsTab.orderedSlots) do
		local item = build.itemsTab.items[slot.selItemId]
		local entry = { slot = slot.slotName, item = item and item.name or nil }
		if slot.nodeId then
			local node = build.spec.nodes[slot.nodeId]
			entry.jewelSocket = true
			entry.socketAllocated = node and node.alloc or false
			entry.pointsNeeded = node and not node.alloc and node.pathDist and node.pathDist < 1000 and node.pathDist or nil
		end
		if slot.slotName:find("^Flask") then entry.flaskActive = slot.active or false end
		local spare = slot.slotName:find("Swap") or slot.slotName:find("Abyssal")
		if item or (not spare and (not slot.nodeId or entry.socketAllocated or (entry.pointsNeeded and entry.pointsNeeded <= 8))) then
			t_insert(res, entry)
		end
	end
	return res
end

function bridge.unequip(slotName)
	local slot = build.itemsTab.slots[slotName]
	if not slot then return { error = "unknown slot: " .. tostring(slotName) } end
	slot:SetSelItemId(0)
	build.itemsTab:PopulateSlots()
	build.itemsTab:AddUndoState()
	recalc()
	return true
end

function bridge.set_flask_active(slotName, active)
	local slot = build.itemsTab.slots[slotName]
	if not slot then return { error = "unknown slot: " .. tostring(slotName) } end
	slot.active = active
	if build.itemsTab.activeItemSet[slotName] then build.itemsTab.activeItemSet[slotName].active = active end
	recalc()
	return bridge.list_slots()
end

function bridge.find_uniques(query, limit)
	local q, res = query:lower(), {}
	for name, item in pairs(main.uniqueDB.list) do
		local hit = name:lower():find(q, 1, true)
		if not hit and item.raw then hit = item.raw:lower():find(q, 1, true) end
		if hit then t_insert(res, { name = name, type = item.type, base = item.baseName, text = item.raw }) end
	end
	table.sort(res, function(a, b)
		local an, bn = a.name:lower():find(q, 1, true) and 0 or 1, b.name:lower():find(q, 1, true) and 0 or 1
		if an ~= bn then return an < bn end
		return a.name < b.name
	end)
	local out = {}
	for i = 1, math.min(#res, limit or 8) do out[i] = res[i] end
	return { total = #res, items = out }
end

function bridge.find_bases(query, itemType)
	local q, res = (query or ""):lower(), {}
	for name, base in pairs(build.data.itemBases) do
		if name:lower():find(q, 1, true) and (not itemType or (base.type or ""):lower() == itemType:lower()) then
			t_insert(res, { name = name, type = base.type, subType = base.subType,
				levelReq = base.req and base.req.level, implicit = base.implicit })
		end
	end
	table.sort(res, function(a, b) return (a.levelReq or 0) > (b.levelReq or 0) end)
	local out = {}
	for i = 1, math.min(#res, 40) do out[i] = res[i] end
	return { total = #res, bases = out }
end

-- ===========================================================================
-- Build level
-- ===========================================================================
function bridge.new_build(className, ascendancy, level)
	newBuild()
	if level then
		build.characterLevel = level
		build.characterLevelAutoMode = false
	end
	if className then
		local r = bridge.set_class(className, ascendancy)
		if r.error then return r end
	end
	recalc()
	return bridge.info()
end

-- Escape hatch: run arbitrary Lua inside the PoB engine. `build`, `main`, `data`, `bridge` are available.
function bridge.run_lua(code)
	local fn, err = loadstring(code, "=run_lua")
	if not fn then return { error = err } end
	local ok, result = pcall(fn)
	if not ok then return { error = tostring(result) } end
	if type(result) == "table" then
		local okJson, encoded = pcall(dkjson.encode, result)
		if okJson and encoded then return { result = dkjson.decode(encoded) } end
		return { result = tostring(result) }
	end
	if type(result) == "number" then result = num(result) end
	return { result = (type(result) == "string" or type(result) == "number" or type(result) == "boolean") and result or tostring(result) }
end

function bridge.key_stats()
	local out, res = build.calcsTab.mainOutput, {}
	for _, k in ipairs(COMPARE) do
		if type(out[k]) == "number" then res[k] = num(out[k]) end
	end
	return res
end

-- ===========================================================================
-- Remaining GUI features: specs, sets, notes, breakdown, minions, import
-- ===========================================================================
function bridge.new_spec(title, copyFrom)
	local tt = build.treeTab
	local spec
	if copyFrom then
		if not tt.specList[copyFrom] then return { error = "no spec " .. tostring(copyFrom) } end
		spec = tt:CopyTree(copyFrom, title)
	else
		spec = new("PassiveSpec"):PassiveSpec(build, latestTreeVersion)
		spec.title = title
		spec:SelectClass(build.spec.curClassId)
		spec:SelectAscendClass(build.spec.curAscendClassId)
		t_insert(tt.specList, spec)
	end
	tt:SetActiveSpec(#tt.specList)
	recalc()
	return bridge.list_specs()
end

function bridge.rename_spec(index, title)
	local spec = build.treeTab.specList[index]
	if not spec then return { error = "no spec " .. tostring(index) } end
	spec.title = title
	return bridge.list_specs()
end

function bridge.delete_spec(index)
	local tt = build.treeTab
	if not tt.specList[index] then return { error = "no spec " .. tostring(index) } end
	if #tt.specList <= 1 then return { error = "cannot delete the only spec" } end
	table.remove(tt.specList, index)
	tt:SetActiveSpec(math.min(tt.activeSpec, #tt.specList))
	recalc()
	return bridge.list_specs()
end

-- Convert the active tree to the newest passive tree version (old builds).
function bridge.convert_tree()
	if build.spec.treeVersion:match("^" .. latestTreeVersion) then
		return { treeVersion = build.spec.treeVersion, note = "already on the latest tree" }
	end
	build.treeTab:ConvertToVersion(latestTreeVersion, true, false)
	recalc()
	return bridge.tree()
end

function bridge.list_item_sets()
	local it, res = build.itemsTab, {}
	for _, id in ipairs(it.itemSetOrderList) do
		t_insert(res, { id = id, title = it.itemSets[id].title or "Default", active = (id == it.activeItemSetId) })
	end
	return res
end

function bridge.set_item_set(opts)
	local it = build.itemsTab
	if opts.new then
		local set = opts.copyFrom and it:CopyItemSet(opts.copyFrom, opts.new) or it:NewItemSet(#it.itemSets + 1, opts.new)
		it:SetActiveItemSet(set.id)
	elseif opts.delete then
		if #it.itemSetOrderList <= 1 then return { error = "cannot delete the only item set" } end
		for i, id in ipairs(it.itemSetOrderList) do
			if id == opts.delete then
				it:DeleteItemSet(id, i)
				if it.activeItemSetId == id then it:SetActiveItemSet(it.itemSetOrderList[1]) end
				break
			end
		end
	elseif opts.id then
		if not it.itemSets[opts.id] then return { error = "no item set " .. tostring(opts.id) } end
		if opts.title then it:RenameItemSet(opts.id, opts.title) end
		it:SetActiveItemSet(opts.id)
	end
	recalc()
	return bridge.list_item_sets()
end

function bridge.list_skill_sets()
	local st, res = build.skillsTab, {}
	for _, id in ipairs(st.skillSetOrderList) do
		t_insert(res, { id = id, title = st.skillSets[id].title or "Default", active = (id == st.activeSkillSetId),
			groups = #st.skillSets[id].socketGroupList })
	end
	return res
end

function bridge.set_skill_set(opts)
	local st = build.skillsTab
	if opts.new then
		local set = opts.copyFrom and st:CopySkillSet(opts.copyFrom, opts.new) or st:NewSkillSet(#st.skillSets + 1, opts.new)
		st:SetActiveSkillSet(set.id)
	elseif opts.delete then
		if #st.skillSetOrderList <= 1 then return { error = "cannot delete the only skill set" } end
		for i, id in ipairs(st.skillSetOrderList) do
			if id == opts.delete then
				st:DeleteSkillSet(id, i)
				if st.activeSkillSetId == id then st:SetActiveSkillSet(st.skillSetOrderList[1]) end
				break
			end
		end
	elseif opts.id then
		if not st.skillSets[opts.id] then return { error = "no skill set " .. tostring(opts.id) } end
		if opts.title then st:RenameSkillSet(opts.id, opts.title) end
		st:SetActiveSkillSet(opts.id)
	end
	recalc()
	return bridge.list_skill_sets()
end

function bridge.get_notes()
	return { notes = build.notesTab.controls.edit.buf }
end

function bridge.set_notes(text)
	build.notesTab.controls.edit:SetText(text)
	build.notesTab.modFlag = true
	return true
end

local function plain(v, depth)
	local t = type(v)
	if t == "number" then return num(v) end
	if t == "string" then return strip(v) end
	if t == "boolean" then return v end
	if t ~= "table" or depth > 4 then return nil end
	local res, n = {}, 0
	for k, x in pairs(v) do
		if type(k) == "number" or type(k) == "string" then
			local p = plain(x, depth + 1)
			if p ~= nil then
				res[type(k) == "number" and k or tostring(k)] = p
				n = n + 1
				if n > 200 then break end
			end
		end
	end
	return res
end

-- How PoB arrived at a number (the Calcs tab breakdown), e.g. TotalDPS, Life, FireResist.
function bridge.breakdown(stat)
	local env = build.calcsTab.calcsEnv
	local bd = env and env.player.breakdown
	if not bd then return { error = "no breakdown available" } end
	if not stat then
		local keys = {}
		for k in pairs(bd) do t_insert(keys, tostring(k)) end
		table.sort(keys)
		return { available = keys }
	end
	if not bd[stat] then return { error = "no breakdown for " .. stat .. "; call without a stat to list keys" } end
	return { stat = stat, value = num(env.player.output[stat]), breakdown = plain(bd[stat], 0) }
end

function bridge.minion_stats()
	local m = build.calcsTab.mainOutput.Minion
	if not m then return { error = "main skill has no minion" } end
	local res = {}
	for k, v in pairs(m) do
		if type(v) == "number" and v ~= 0 then res[k] = num(v) end
	end
	return res
end

function bridge.find_rare_templates(query)
	local q, res = (query or ""):lower(), {}
	for name, item in pairs(main.rareDB.list) do
		if name:lower():find(q, 1, true) or (item.baseName or ""):lower():find(q, 1, true) or (item.type or ""):lower():find(q, 1, true) then
			t_insert(res, { name = name, type = item.type, base = item.baseName, text = item.raw })
		end
	end
	table.sort(res, function(a, b) return a.name < b.name end)
	local out = {}
	for i = 1, math.min(#res, 10) do out[i] = res[i] end
	return { total = #res, items = out }
end

-- Import a character from the official PoE API responses (fetched by the Python side).
function bridge.import_character(charJson, itemsJson, passivesJson)
	local char, items, passives = dkjson.decode(charJson), dkjson.decode(itemsJson), dkjson.decode(passivesJson)
	if not char or not items or not passives then return { error = "could not parse character data" } end
	newBuild()
	local itemData = copyTable(char)
	itemData.equipment = items.items
	itemData.guardian = items.guardian
	build.importTab:ImportItemsAndSkills(itemData, true, true, false)
	passives.bandit_choice = passives.bandit_choice or build.configTab.input.bandit
	passives.pantheon_major = passives.pantheon_major or build.configTab.input.pantheonMajorGod
	passives.pantheon_minor = passives.pantheon_minor or build.configTab.input.pantheonMinorGod
	local treeData = copyTable(char)
	treeData.passives = passives
	treeData.jewels = passives.items
	build.importTab:ImportPassiveTreeAndJewels(treeData, true)
	recalc()
	pcall(function() build.mainSocketGroup = build.importTab:GuessMainSocketGroup() end)
	recalc()
	return bridge.info()
end
