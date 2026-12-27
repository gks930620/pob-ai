-- Easy PoB: what the simple screen needs, in one call each.
-- Loaded into the same hidden engine as bridge/helpers.lua; nothing here changes PoB's own files.
local t_insert = table.insert

if not Korean then
	BRIDGE_DIR = EASY_BRIDGE_DIR
	dofile(BRIDGE_DIR .. "/korean.lua")
end
pcall(Korean.set, true, true)   -- load the dictionary; the PoB window's language choice stays as it is
Korean.on = false -- only used as a dictionary here; PoB itself keeps drawing nothing

local function strip(s)
	return (tostring(s):gsub("%^x%x%x%x%x%x%x", ""):gsub("%^%d", ""))
end

local function T(s)
	if s == nil then return nil end
	s = strip(s)
	local ok, res = pcall(Korean.tr, s)
	return ok and strip(res) or s
end

-- the label of a setting: "Is the enemy Shocked?" keeps its colon-less form
local function label(s)
	local raw = tostring(s):gsub("[%s:]+$", "")
	local core = strip(raw)
	local ko = T(core)
	if ko == core then ko = T(core .. ":"):gsub("[%s:]+$", "") end
	if ko == core and raw ~= core then
		-- labels with a colour inside ("Enemy ^xE05030Fire Resistance") are in the dictionary with it
		for _, try in ipairs({ raw, raw .. ":", "^7" .. raw, "^7" .. raw .. ":" }) do
			local ok, res = pcall(Korean.tr, try)
			if ok and res ~= try then return (strip(res):gsub("[%s:]+$", "")) end
		end
	end
	return ko
end

local function num(v)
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

-- ---------------------------------------------------------------------------
-- Items
-- ---------------------------------------------------------------------------
local MAIN_SLOTS = { "Weapon 1", "Weapon 2", "Helmet", "Body Armour", "Gloves", "Boots", "Amulet", "Ring 1", "Ring 2", "Belt",
	"Flask 1", "Flask 2", "Flask 3", "Flask 4", "Flask 5" }
local SLOT_KO = { ["Weapon 1"] = "무기", ["Weapon 2"] = "보조장비", Helmet = "투구", ["Body Armour"] = "갑옷", Gloves = "장갑",
	Boots = "장화", Amulet = "목걸이", ["Ring 1"] = "반지 1", ["Ring 2"] = "반지 2", Belt = "허리띠",
	["Flask 1"] = "플라스크 1", ["Flask 2"] = "플라스크 2", ["Flask 3"] = "플라스크 3", ["Flask 4"] = "플라스크 4", ["Flask 5"] = "플라스크 5" }

local function itemInfo(item)
	local lines = {}
	local function add(list, kind)
		for _, l in ipairs(list or {}) do
			if l.line and (not l.variantList or item:CheckModLineVariant(l)) then
				local k = kind
				if l.crafted then k = "crafted" elseif l.fractured then k = "fractured" end
				t_insert(lines, { t = T(l.line), k = k, e = l.line })
			end
		end
	end
	add(item.enchantModLines, "enchant")
	add(item.implicitModLines, "implicit")
	add(item.explicitModLines, "explicit")
	local sockets = {}
	for _, s in ipairs(item.sockets or {}) do t_insert(sockets, { c = s.color, g = s.group }) end
	local title = item.title and item.title ~= "" and item.title or nil
	return {
		name = title and T(title) or T(item.baseName or item.name),
		base = title and T(item.baseName) or nil,
		en = item.name, titleEn = title, baseEn = item.baseName,
		rarity = item.rarity,
		type = item.type,
		quality = item.quality,
		lines = lines,
		sockets = sockets,
	}
end

local function gemInfo(gem)
	local support = gem.gemData and gem.gemData.grantedEffect and gem.gemData.grantedEffect.support or false
	local color = gem.gemData and (gem.gemData.tags.strength and "R" or gem.gemData.tags.dexterity and "G" or gem.gemData.tags.intelligence and "B") or "W"
	return { name = T(gem.nameSpec), en = gem.nameSpec, level = gem.level, quality = gem.quality, enabled = gem.enabled,
		support = support, color = color }
end

local function groups()
	local res = {}
	for i, g in ipairs(build.skillsTab.socketGroupList) do
		local gems = {}
		for _, gem in ipairs(g.gemList) do t_insert(gems, gemInfo(gem)) end
		local skills = {}
		for a, s in ipairs(g.displaySkillList or {}) do
			t_insert(skills, { index = a, name = T(s.activeEffect.grantedEffect.name) })
		end
		t_insert(res, { index = i, slot = g.slot, label = g.label ~= "" and g.label or nil, enabled = g.enabled,
			main = (i == build.mainSocketGroup), source = g.source and T(g.source) or nil, gems = gems,
			skills = skills, mainActive = g.mainActiveSkill or 1 })
	end
	return res
end

-- ---------------------------------------------------------------------------
-- The numbers on the left
-- ---------------------------------------------------------------------------
local function stats()
	local o = build.calcsTab.mainOutput
	local env = build.calcsTab.mainEnv
	local skill = env and env.player.mainSkill
	local m = o.Minion
	local function pick(...)
		for _, k in ipairs({ ... }) do
			local v = o[k]
			if type(v) == "number" and v > 0 then return v end
		end
		return 0
	end
	local hit = pick("CombinedDPS", "TotalDPS")
	local full = pick("FullDPS")
	local minion = m and math.max(m.CombinedDPS or 0, m.TotalDPS or 0) or 0
	local res = {
		skill = skill and T(skill.activeEffect.grantedEffect.name) or nil,
		dps = num(math.max(hit, minion)), fullDps = num(full), minion = minion > hit,
		hitDps = num(o.TotalDPS), dot = num(o.TotalDot), speed = num(o.Speed), crit = num(o.CritChance), critMulti = num(o.CritMultiplier),
		hitChance = num(o.HitChance), average = num(o.AverageDamage),
		str = o.Str, dex = o.Dex, int = o.Int,
		moveSpeed = o.EffectiveMovementSpeedMod and num((o.EffectiveMovementSpeedMod - 1) * 100) or 0,
		charges = { power = o.PowerChargesMax, frenzy = o.FrenzyChargesMax, endurance = o.EnduranceChargesMax },
		life = num(o.Life), lifeUnreserved = num(o.LifeUnreserved), es = num(o.EnergyShield), mana = num(o.Mana), manaUnreserved = num(o.ManaUnreserved),
		ward = num(o.Ward), armour = num(o.Armour), evasion = num(o.Evasion), evadeChance = num(o.EvadeChance),
		block = num(o.EffectiveBlockChance or o.BlockChance), spellBlock = num(o.EffectiveSpellBlockChance or o.SpellBlockChance),
		suppress = num(o.EffectiveSpellSuppressionChance or o.SpellSuppressionChance),
		physReduction = num(o.PhysicalDamageReduction),
		res = { fire = o.FireResist, cold = o.ColdResist, lightning = o.LightningResist, chaos = o.ChaosResist },
		over = { fire = o.FireResistOverCap, cold = o.ColdResistOverCap, lightning = o.LightningResistOverCap, chaos = o.ChaosResistOverCap },
		ehp = num(o.TotalEHP),
		maxHit = { phys = num(o.PhysicalMaximumHitTaken), fire = num(o.FireMaximumHitTaken), cold = num(o.ColdMaximumHitTaken),
			lightning = num(o.LightningMaximumHitTaken), chaos = num(o.ChaosMaximumHitTaken) },
		lifeRegen = num(o.LifeRegenRecovery), esRegen = num(o.EnergyShieldRegenRecovery), manaRegen = num(o.ManaRegenRecovery),
		lifeLeech = num(o.LifeLeechGainRate), esRecharge = num(o.EnergyShieldRecharge),
		reqStr = o.ReqStr, reqDex = o.ReqDex, reqInt = o.ReqInt,
	}
	return res
end

-- Things a new player should fix first, in plain words.
local function warnings(s)
	local w = {}
	for _, r in ipairs({ { "fire", "화염" }, { "cold", "냉기" }, { "lightning", "번개" } }) do
		local v = s.res[r[1]] or 0
		if v < 75 then t_insert(w, r[2] .. " 저항이 " .. v .. "%입니다. 75%까지 올리세요.") end
	end
	if (s.res.chaos or 0) < 0 then t_insert(w, "카오스 저항이 " .. s.res.chaos .. "%입니다. 0% 이상을 권합니다.") end
	if (s.reqStr or 0) > (s.str or 0) then t_insert(w, "힘이 모자랍니다 (" .. s.str .. " / 필요 " .. s.reqStr .. ").") end
	if (s.reqDex or 0) > (s.dex or 0) then t_insert(w, "민첩이 모자랍니다 (" .. s.dex .. " / 필요 " .. s.reqDex .. ").") end
	if (s.reqInt or 0) > (s.int or 0) then t_insert(w, "지능이 모자랍니다 (" .. s.int .. " / 필요 " .. s.reqInt .. ").") end
	if (s.manaUnreserved or 0) < 0 then t_insert(w, "마나 점유가 100%를 넘었습니다. 오라를 줄이세요.") end
	local used, ascUsed = build.spec:CountAllocNodes()
	local extra = build.calcsTab.mainOutput.ExtraPoints or 0
	local have = math.max(build.characterLevel - 1, 0) + 22 + extra
	if used > have then t_insert(w, "패시브 포인트를 " .. (used - have) .. "개 더 썼습니다.") end
	return w
end

function bridge.easy_state()
	local spec = build.spec
	local used, ascUsed = spec:CountAllocNodes()
	local extra = build.calcsTab.mainOutput.ExtraPoints or 0
	local slots = {}
	for _, name in ipairs(MAIN_SLOTS) do
		local slot = build.itemsTab.slots[name]
		local item = slot and build.itemsTab.items[slot.selItemId]
		t_insert(slots, { slot = name, label = SLOT_KO[name], item = item and itemInfo(item) or nil,
			active = name:find("^Flask") and (slot.active or false) or nil })
	end
	local jewels = {}
	for _, slot in ipairs(build.itemsTab.orderedSlots) do
		local item = build.itemsTab.items[slot.selItemId]
		if slot.nodeId and (item or spec.allocNodes[slot.nodeId]) then
			t_insert(jewels, { slot = slot.slotName, node = slot.nodeId, item = item and itemInfo(item) or nil,
				allocated = spec.allocNodes[slot.nodeId] ~= nil })
		end
	end
	local s = stats()
	local alloc = {}
	for id in pairs(spec.allocNodes) do t_insert(alloc, id) end
	local masteries = {}
	for id, eff in pairs(spec.masterySelections) do masteries[tostring(id)] = eff end
	return {
		info = { name = build.buildName, level = build.characterLevel, autoLevel = build.characterLevelAutoMode or false,
			class = spec.curClassName, classKo = T(spec.curClassName),
			ascendancy = spec.curAscendClassName, ascendancyKo = T(spec.curAscendClassName),
			points = used, pointsMax = math.max(build.characterLevel - 1, 0) + 22 + extra, ascPoints = ascUsed, ascPointsMax = 8,
			bandit = build.bandit, treeVersion = spec.treeVersion, mainGroup = build.mainSocketGroup },
		stats = s, warnings = warnings(s), slots = slots, jewels = jewels, groups = groups(),
		alloc = alloc, masteries = masteries,
	}
end

-- ---------------------------------------------------------------------------
-- Settings: only what PoB itself would show for this build, unless asked for all
-- ---------------------------------------------------------------------------
local SECTION_KO = { General = "일반", ["When In Combat"] = "전투 중", ["For Effective DPS"] = "적 상태", ["Skill Options"] = "스킬 옵션",
	["Map Modifiers and Player Debuffs"] = "지도·디버프", ["Boss Options"] = "적 능력치", ["Custom Modifiers"] = "직접 입력" }

function bridge.easy_config(all)
	local tab = build.configTab
	local sections, cur = {}, nil
	for _, opt in ipairs(require("Modules.ConfigOptions")) do
		if opt.section then
			cur = { name = SECTION_KO[opt.section] or T(opt.section), en = opt.section, options = {} }
			t_insert(sections, cur)
		elseif opt.var and opt.label and cur and opt.type ~= "text" then
			local ctl = tab.varControls[opt.var]
			local ok, shown = pcall(function() return ctl and ctl:IsShown() end)
			local value = tab.input[opt.var]
			if all or (ok and shown) or value ~= nil then
				local list
				if opt.list then
					list = {}
					for _, e in ipairs(opt.list) do t_insert(list, { val = e.val, label = T(e.label) }) end
				end
				if value == nil and opt.list then
					value = opt.list[opt.defaultIndex or 1] and opt.list[opt.defaultIndex or 1].val
				end
				t_insert(cur.options, { var = opt.var, label = label(opt.label), en = strip(opt.label), type = opt.type, list = list,
					value = value, set = tab.input[opt.var] ~= nil,
					tip = type(opt.tooltip) == "string" and T(opt.tooltip) or nil })
			end
		end
	end
	local out = {}
	for _, s in ipairs(sections) do if #s.options > 0 then t_insert(out, s) end end
	return out
end

function bridge.easy_set_config(var, value)
	if value == false or value == "" then value = nil end
	build.configTab.input[var] = value
	build.configTab:BuildModList()
	pcall(build.configTab.UpdateControls, build.configTab)
	recalc()
	return true
end

-- ---------------------------------------------------------------------------
-- Passive tree: where every node is (sent once), then only what is taken
-- ---------------------------------------------------------------------------
local KIND = { Normal = 0, Notable = 1, Keystone = 2, Mastery = 3, Socket = 4, ClassStart = 5, AscendClassStart = 6 }

local function nodeGeo(node)
	local links = {}
	for _, other in ipairs(node.linked or {}) do
		if other.id and other.id > node.id then t_insert(links, other.id) end
	end
	local sd = {}
	for _, line in ipairs(node.sd or {}) do t_insert(sd, T(line)) end
	return { id = node.id, x = math.floor(node.x or 0), y = math.floor(node.y or 0), k = KIND[node.type] or 0,
		n = T(node.dn or ""), s = sd, l = links, a = node.ascendancyName, st = node.startArt and true or nil,
		ic = node.icon, g = node.g, o = node.o, an = node.angle }
end

function bridge.easy_tree()
	local nodes = {}
	for id, node in pairs(build.spec.nodes) do
		if node.x and node.y and node.type ~= "OnlyImage" and not node.isProxy then
			t_insert(nodes, nodeGeo(node))
		end
	end
	local tree = build.spec.tree
	local groups = {}
	for id, g in pairs(tree.groups) do groups[tostring(id)] = { math.floor(g.x), math.floor(g.y) } end
	-- where each node picture sits in PoB's own sprite sheets (the files are in pob/src/TreeData)
	local art = {}
	for _, kind in ipairs({ "normalActive", "normalInactive", "notableActive", "notableInactive", "keystoneActive", "keystoneInactive",
		"mastery", "masteryInactive", "masteryConnected", "masteryActiveSelected" }) do
		local sheet = tree.sprites[kind]
		if sheet and sheet.coords then
			local coords = {}
			for icon, c in pairs(sheet.coords) do coords[icon] = { c.x, c.y, c.w, c.h } end
			art[kind] = { file = (sheet.filename or ""):match("([^/]+)%?") or (sheet.filename or ""):match("([^/]+)$"), coords = coords }
		end
	end
	return { version = build.spec.treeVersion, nodes = nodes, ascendancy = build.spec.curAscendClassName,
		groups = groups, radii = tree.orbitRadii, art = art }
end

function bridge.easy_node(id)
	local node = build.spec.nodes[tonumber(id)]
	if not node then return { error = "없는 노드입니다" } end
	local res = { id = node.id, name = T(node.dn or ""), alloc = node.alloc or false,
		dist = (not node.alloc and node.pathDist and node.pathDist < 1000) and node.pathDist or nil, stats = {} }
	for _, line in ipairs(node.sd or {}) do t_insert(res.stats, T(line)) end
	if node.type == "Mastery" and node.masteryEffects then
		res.options = {}
		local taken = {}
		for nid, eid in pairs(build.spec.masterySelections) do if nid ~= node.id then taken[eid] = true end end
		for _, e in ipairs(node.masteryEffects) do
			local lines = {}
			for _, line in ipairs(e.stats or {}) do t_insert(lines, T(line)) end
			t_insert(res.options, { effect = e.effect, stats = lines, taken = taken[e.effect] or false,
				selected = build.spec.masterySelections[node.id] == e.effect })
		end
	end
	if node.path and not node.alloc then
		res.path = {}
		for _, p in ipairs(node.path) do t_insert(res.path, p.id) end
	end
	return res
end

-- What taking this node would change (nothing is kept).
function bridge.easy_node_gain(id)
	local node = build.spec.nodes[tonumber(id)]
	if not node or node.alloc or not node.path then return {} end
	local calcFunc, base = build.calcsTab:GetMiscCalculator()
	local add = {}
	for _, p in ipairs(node.path) do add[p] = true end
	local out = calcFunc({ addNodes = add })
	local function dps(o)
		local v = math.max(o.CombinedDPS or 0, o.TotalDPS or 0, o.FullDPS or 0)
		if o.Minion then v = math.max(v, o.Minion.CombinedDPS or 0, o.Minion.TotalDPS or 0) end
		return v
	end
	local function pct(a, b) if not a or a == 0 then return nil end return num((b - a) / a * 100) end
	return { points = #node.path, dps = pct(dps(base), dps(out)), ehp = pct(base.TotalEHP, out.TotalEHP),
		life = num((out.Life or 0) - (base.Life or 0)), es = num((out.EnergyShield or 0) - (base.EnergyShield or 0)) }
end

function bridge.easy_toggle_node(id, effect)
	local spec = build.spec
	local node = spec.nodes[tonumber(id)]
	if not node then return { error = "없는 노드입니다" } end
	if node.alloc and not effect then
		if node.type == "ClassStart" or node.type == "AscendClassStart" then return { error = "시작 지점은 뺄 수 없습니다" } end
		spec:DeallocNode(node)
	else
		if not node.alloc and not node.path then return { error = "여기까지 이어지는 길이 없습니다" } end
		if node.type == "Mastery" then
			local eff = effect and spec.tree.masteryEffects[effect]
			if not eff then return { error = "특화 효과를 골라 주세요", needEffect = true } end
			for nid, eid in pairs(spec.masterySelections) do
				if eid == effect and nid ~= node.id then return { error = "이미 다른 곳에서 고른 효과입니다" } end
			end
			node.sd = eff.sd
			node.allMasteryOptions = false
			spec.tree:ProcessStats(node)
			spec.masterySelections[node.id] = eff.id
		end
		if not node.alloc then spec:AllocNode(node) end
	end
	spec:AddUndoState()
	recalc()
	return true
end

function bridge.easy_undo(redo)
	local spec = build.spec
	if redo then spec:Redo() else spec:Undo() end
	recalc()
	return true
end

function bridge.easy_classes()
	local res = {}
	for id, class in pairs(build.spec.tree.classes) do
		local asc = {}
		for aid, a in pairs(class.classes) do
			if aid ~= 0 then t_insert(asc, { name = a.name, ko = T(a.name) }) end
		end
		table.sort(asc, function(a, b) return a.name < b.name end)
		t_insert(res, { id = id, name = class.name, ko = T(class.name), ascendancies = asc })
	end
	table.sort(res, function(a, b) return a.id < b.id end)
	return res
end

function bridge.easy_set_level(level)
	if level then
		build.characterLevel = math.max(1, math.min(100, tonumber(level) or 1))
		build.characterLevelAutoMode = false
	else
		build.characterLevelAutoMode = true
	end
	recalc()
	return true
end

function bridge.easy_set_flask(slotName, on)
	local slot = build.itemsTab.slots[slotName]
	if not slot then return { error = "없는 칸입니다" } end
	slot.active = on and true or false
	-- the item set is what PoB saves; without it the choice is gone after saving or undoing a suggestion
	local set = build.itemsTab.activeItemSet
	if set and set[slotName] then set[slotName].active = slot.active end
	build.itemsTab:AddUndoState()
	recalc()
	return true
end

-- Gems and unique items, found by their Korean or English name.
-- The name that is exactly what was typed first, then names starting with it, then the rest.
local function closest(q)
	local function rank(x)
		local ko, en = x.name:lower(), x.en:lower()
		if ko == q or en == q then return 0 end
		if ko:sub(1, #q) == q or en:sub(1, #q) == q then return 1 end
		return 2
	end
	return function(a, b)
		local ra, rb = rank(a), rank(b)
		if ra ~= rb then return ra < rb end
		return a.name < b.name
	end
end

function bridge.easy_find_gems(query, kind)
	local q, res = (query or ""):lower(), {}
	for _, g in pairs(build.data.gems) do
		local ge = g.grantedEffect
		if ge and not ge.hideFromGemList then
			local isSupport = ge.support or false
			local ko = T(g.name)
			if (kind ~= "support" or isSupport) and (kind ~= "active" or not isSupport)
				and (q == "" or g.name:lower():find(q, 1, true) or ko:lower():find(q, 1, true)) then
				t_insert(res, { name = ko, en = g.name, support = isSupport, level = g.naturalMaxLevel,
					color = g.tags.strength and "R" or g.tags.dexterity and "G" or g.tags.intelligence and "B" or "W" })
			end
		end
	end
	table.sort(res, closest(q))
	local out = {}
	for i = 1, math.min(#res, 50) do out[i] = res[i] end
	return { total = #res, gems = out }
end

function bridge.easy_find_uniques(query, slotName)
	local guard = 0
	while (main.uniqueDB.loading or main.rareDB.loading) and guard < 2000 do
		runCallback("OnFrame")
		guard = guard + 1
	end
	local q, res = (query or ""):lower(), {}
	local slot = slotName and build.itemsTab.slots[slotName]
	for name, item in pairs(main.uniqueDB.list) do
		local title = item.title or name
		local ko = T(title)
		if (q == "" or name:lower():find(q, 1, true) or ko:lower():find(q, 1, true))
			and (not slot or build.itemsTab:IsItemValidForSlot(item, slotName)) then
			t_insert(res, { name = ko, en = name, base = T(item.baseName), text = item.raw })
		end
	end
	table.sort(res, closest(q))
	local out = {}
	for i = 1, math.min(#res, 40) do out[i] = res[i] end
	return { total = #res, items = out }
end


-- ---------------------------------------------------------------------------
-- Rare items: a base and modifiers picked from a list
-- ---------------------------------------------------------------------------
local SLOT_TYPES = { Helmet = { "Helmet" }, ["Body Armour"] = { "Body Armour" }, Gloves = { "Gloves" }, Boots = { "Boots" },
	Amulet = { "Amulet" }, ["Ring 1"] = { "Ring" }, ["Ring 2"] = { "Ring" }, Belt = { "Belt" } }

function bridge.easy_find_bases(query, slotName)
	local q, res = (query or ""):lower(), {}
	local slot = build.itemsTab.slots[slotName]
	local types = SLOT_TYPES[slotName]
	for name, base in pairs(build.data.itemBases) do
		local ko = T(name)
		local fits = false
		if types then
			for _, t in ipairs(types) do fits = fits or base.type == t end
		elseif slotName:find("^Flask") then fits = base.type == "Flask"
		elseif slot and slot.nodeId then fits = base.type == "Jewel"
		elseif slotName == "Weapon 1" then fits = base.weapon ~= nil
		elseif slotName == "Weapon 2" then fits = base.weapon ~= nil or base.type == "Shield" or base.type == "Quiver"
		end
		if fits and not base.hidden and (q == "" or name:lower():find(q, 1, true) or ko:lower():find(q, 1, true)) then
			t_insert(res, { name = ko, en = name, level = base.req and base.req.level or 0, type = T(base.subType or base.type),
				implicit = base.implicit })
		end
	end
	table.sort(res, function(a, b) if a.level ~= b.level then return a.level > b.level end return a.name < b.name end)
	local out = {}
	for i = 1, math.min(#res, 40) do out[i] = res[i] end
	return { total = #res, bases = out }
end

-- "+(175-189) to maximum Life" -> "+189 to maximum Life" (the best roll)
local function best(line)
	return (line:gsub("%((%-?[%d%.]+)%-(%-?[%d%.]+)%)", "%2"))
end

function bridge.easy_find_mods(query, baseName)
	local q = (query or ""):lower()
	local base = build.data.itemBases[baseName]
	local tags = base and base.tags or {}
	local seen, res = {}, {}
	for id, mod in pairs(data.itemMods.Item) do
		if mod.type == "Prefix" or mod.type == "Suffix" then
			local ok = false
			for i, key in ipairs(mod.weightKey or {}) do
				if tags[key] or key == "default" then
					ok = (mod.weightVal[i] or 0) > 0
					break
				end
			end
			if ok then
				local en = best(table.concat(mod, "\n"))
				local ko = T(en)
				if ko == en and en:find("\n") then
					local parts = {}
					for line in (en .. "\n"):gmatch("([^\n]*)\n") do t_insert(parts, T(line)) end
					ko = table.concat(parts, " / ")
				end
				if (q == "" or en:lower():find(q, 1, true) or ko:lower():find(q, 1, true)) then
					-- one entry per kind of modifier: its highest tier
					local old = seen[mod.group]
					if not old or (mod.level or 0) > old.level then
						seen[mod.group] = { name = ko, en = en, level = mod.level or 0, kind = mod.type == "Prefix" and "접두" or "접미" }
					end
				end
			end
		end
	end
	for _, m in pairs(seen) do t_insert(res, m) end
	table.sort(res, function(a, b) return a.name < b.name end)
	local out = {}
	for i = 1, math.min(#res, 60) do out[i] = res[i] end
	return { total = #res, mods = out }
end

function bridge.easy_make_rare(slotName, baseName, lines, name)
	local base = build.data.itemBases[baseName]
	if not base then return { error = "없는 종류입니다" } end
	local text = { "Rarity: RARE", name ~= "" and name or "New Item", baseName }
	local implicits = {}
	if base.implicit then
		for line in (base.implicit .. "\n"):gmatch("([^\n]*)\n") do if line ~= "" then t_insert(implicits, line) end end
	end
	t_insert(text, "Implicits: " .. #implicits)
	for _, l in ipairs(implicits) do t_insert(text, l) end
	for _, l in ipairs(lines or {}) do
		for line in (l .. "\n"):gmatch("([^\n]*)\n") do if line ~= "" then t_insert(text, line) end end
	end
	return bridge.equip_item(table.concat(text, "\n"), slotName)
end

-- ---------------------------------------------------------------------------
-- Own AI: one round of the tree search from 자체AI/탐색/search.lua
-- (takes out the points that matter least, spends them where PoB's score rises most)
-- ---------------------------------------------------------------------------
function bridge.easy_ai_round(dpsWeight, ehpWeight)
	if not search then return { error = "자체 AI(자체AI/탐색/search.lua)를 찾지 못했습니다" } end
	local dkjson = require "dkjson"
	local r = dkjson.decode(search.round(dpsWeight, ehpWeight, 5, 6))
	if r.error then return { error = "점수를 낼 수 없습니다. 주 스킬과 장비가 있는지 확인하세요." } end
	local function names(list)
		local out = {}
		for i, n in ipairs(list or {}) do out[i] = T(n) end
		return out
	end
	r.removed, r.added = names(r.removed), names(r.added)
	return r
end

-- Korean names for a list of item, gem and slot names (the suggestions of 자체AI/추천 come in English)
function bridge.easy_names(list)
	local out = {}
	for _, name in ipairs(list or {}) do out[name] = SLOT_KO[name] or T(name) end
	return out
end

function bridge.easy_ai_advise(protectJson, shortlistJson, tasteJson)
	if search then search.advise(protectJson, shortlistJson, tasteJson) end
	return true
end
