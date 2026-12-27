-- Trial and error on the passive tree, scored by Path of Building's own calculator.
-- Loaded into the headless engine by improve_tree.py. Nothing here knows what is "good":
-- it only tries a change, reads the numbers PoB calculates, and keeps the change if they went up.
local dkjson = require "dkjson"
search = {}

local function recalc()
	build.buildFlag = true
	runCallback("OnFrame")
end

local function dpsOf(o)
	local m = o.Minion
	-- some skills hit by themselves and also bring minions (Dominating Blow): the larger of the two counts
	local best = 0
	for _, d in ipairs({ o.CombinedDPS or o.TotalDPS or 0, m and (m.CombinedDPS or m.TotalDPS) or 0 }) do
		if d == d and d ~= math.huge and d > best then best = d end
	end
	return best
end

local function ehpOf(o)
	local e = o.TotalEHP or 0
	if e ~= e or e == math.huge then return 0 end
	return e
end

-- One number for "how good": damage and toughness multiplied, each with a weight.
local W = { dps = 1, ehp = 1 }
local function score(o)
	local d, e = dpsOf(o), ehpOf(o)
	if d <= 0 or e <= 0 then return 0 end
	return math.exp(W.dps * math.log(d) + W.ehp * math.log(e))
end

-- Things a change must not break: attribute requirements of gear and gems, and room for reservations.
local NEEDS = { { "Str", "ReqStr" }, { "Dex", "ReqDex" }, { "Int", "ReqInt" } }
local function problems(o)
	local n = 0
	for _, p in ipairs(NEEDS) do
		if (o[p[1]] or 0) < (o[p[2]] or 0) then n = n + 1 end
	end
	if (o.ManaUnreserved or 0) < 0 then n = n + 1 end
	if (o.LifeUnreserved or 1) <= 0 then n = n + 1 end
	return n
end

local function plain(node)
	return not node.ascendancyName and not node.expansionJewel and node.type ~= "ClassStart"
		and node.type ~= "AscendClassStart" and node.type ~= "Socket"
end

-- An imported character comes with PoB's empty settings, which describe no fight at all: no charges,
-- Trinity at 0 resonance, Herald of Agony at 0 Virulence. Nodes and gems that feed those then look worthless.
-- These are the values a player keeps up while fighting a boss.
local FIGHT = {
	usePowerCharges = true, useFrenzyCharges = true, useEnduranceCharges = true,
	configResonanceCount = 50, configUnholyResonanceCount = 50,   -- Trinity / Unholy Trinity, near the cap
	heraldOfAgonyVirulenceStack = 40,                              -- the usual maximum
	toxicRainPodOverlap = 99,              -- all pods on a boss; PoB caps it at the projectile count (default 1)
}
function search.fight_settings()
	for k, v in pairs(FIGHT) do build.configTab.input[k] = v end
	build.configTab:BuildModList()
	recalc()
end

-- Which skill is this build about? Asking PoB "which deals the most damage" alone is not enough: a
-- character that took its gear off, an aura bot or a spectre summoner (the import does not say which
-- spectre) has no damage PoB can see, and then a movement skill or an on-kill explosion wins.
--   1st: skills a player invested a main link in (4+ supports); the one with the most damage
--   2nd: other damage skills, if they deal serious damage (Death's Oath, autobombers)
--   else: no main skill, and the build is not used for learning or prices
local MAIN_SUPPORTS, MIN_MAIN, MIN_OTHER = 4, 20000, 100000
local NEVER = { "Guard", "Warcry", "Mark", "AppliesCurse" }                     -- never the main skill
local NEVER_NAMED = { ["On Kill Monster Explosion"] = true, ["Default Attack"] = true }
local HELPERS = { "Travel", "Blink", "Movement", "Golem", "Triggered" }         -- only with a main link
local GEAR = { "Weapon 1", "Weapon 2", "Helmet", "Body Armour", "Gloves", "Boots", "Amulet", "Ring 1", "Ring 2", "Belt" }

local function has(skill, list)
	for _, t in ipairs(list) do if skill.skillTypes[SkillType[t]] then return true end end
	return false
end

local function gearWorn()
	local n = 0
	for _, slot in ipairs(GEAR) do
		local s = build.itemsTab.slots[slot]
		if s and s.selItemId and s.selItemId ~= 0 then n = n + 1 end
	end
	return n
end

-- Damage of one active skill; for a minion, of its best attack (PoB selects the first: Herald of
-- Agony's crawler gets Mortar, 49 thousand, instead of Tail Spike, 5.7 million).
local function tryMain(c, attack)
	build.mainSocketGroup = c.group
	local g = build.skillsTab.socketGroupList[c.group]
	g.mainActiveSkill = c.index
	recalc()
	local a = g.displaySkillList and g.displaySkillList[c.index]
	local s = build.calcsTab.mainEnv and build.calcsTab.mainEnv.player.mainSkill
	if not (a and s and s.minion and s.minion.activeSkillList) then return dpsOf(build.calcsTab.mainOutput) end
	local src = a.activeEffect.srcInstance
	if not src then return dpsOf(build.calcsTab.mainOutput) end
	local best, bestM
	for m = attack or 1, attack or #s.minion.activeSkillList do
		src.skillMinionSkill, src.skillMinionSkillCalcs = m, m
		recalc()
		local d = dpsOf(build.calcsTab.mainOutput)
		if not best or d > best then best, bestM = d, m end
	end
	return best or 0, bestM
end

function search.pick_main()
	recalc()
	local linked, others, vaal, spectre = {}, {}, {}, nil
	for i, g in ipairs(build.skillsTab.socketGroupList) do
		if g.enabled then
			for a, s in ipairs(g.displaySkillList or {}) do
				local name = s.activeEffect.grantedEffect.name
				local c = { group = i, index = a, name = name, supports = #(s.supportList or {}) }
				if not has(s, NEVER) and not NEVER_NAMED[name] then
					if name:match("^Vaal ") then vaal[#vaal + 1] = c
					elseif c.supports >= MAIN_SUPPORTS then
						linked[#linked + 1] = c
						if name:match("^Raise Spectre") then spectre = c end
					elseif not has(s, HELPERS) or (s.skillTypes[SkillType.Triggered] and g.source) then
						others[#others + 1] = c
					end
				end
			end
		end
	end
	local function best(list, floor)
		local top
		for _, c in ipairs(list) do
			c.dps, c.attack = tryMain(c)
			if c.dps >= floor and (not top or c.dps > top.dps) then top = c end
		end
		return top
	end
	-- a Vaal skill is used now and then, so it comes last
	local main = best(linked, MIN_MAIN)
	local known = main ~= nil
	if not main and spectre then main = spectre end
	if not main then
		main = best(others, MIN_OTHER) or best(vaal, MIN_OTHER)
		known = main ~= nil
	end
	if main then tryMain(main, main.attack) else build.mainSocketGroup = 1 recalc() end
	local worn = gearWorn()
	return dkjson.encode({ group = main and main.group, skill = main and main.name,
		minionSkill = main and main.attack and build.calcsTab.mainEnv.player.mainSkill.minion.mainSkill.activeEffect.grantedEffect.name or nil,
		dps = known and dpsOf(build.calcsTab.mainOutput) or 0, worn = worn, real = known and worn >= 8 })
end

function search.state()
	local o = build.calcsTab.mainOutput
	local used = build.spec:CountAllocNodes()
	return dkjson.encode({ dps = dpsOf(o), ehp = ehpOf(o), life = o.Life or 0, es = o.EnergyShield or 0,
		score = score(o), problems = problems(o), points = used })
end

-- Top players' taste, from the trained model: node id -> (how likely a top player takes it) - 0.5.
-- It turns into a bonus on the score, so a liked notable is only given up for a clearly better one.
local function taste(nodes)
	local t = 0
	if not search.taste then return 0 end
	for _, n in ipairs(nodes) do
		if n.type == "Notable" then t = t + (search.taste[n.id] or 0) end
	end
	return t
end
local function liking(t) return math.exp((search.beta or 0.3) * t) end

-- PoB's own undo (RestoreUndoState) rebuilds the tree from a list of ids and loses the nodes of
-- cluster jewels on the way, so the search keeps its own: which nodes were allocated, which masteries.
local function snapshot()
	local ids, m = {}, {}
	for id in pairs(build.spec.allocNodes) do ids[id] = true end
	for k, v in pairs(build.spec.masterySelections) do m[k] = v end
	return { ids = ids, m = m }
end

local function restore(snap)
	local spec = build.spec
	for id, node in pairs(spec.allocNodes) do
		if not snap.ids[id] then node.alloc = false spec.allocNodes[id] = nil end
	end
	local missing = {}
	for id in pairs(snap.ids) do
		local node = spec.nodes[id]
		if node and not node.alloc then node.alloc = true spec.allocNodes[id] = node
		elseif not node then missing[#missing + 1] = id end
	end
	for k in pairs(spec.masterySelections) do spec.masterySelections[k] = nil end
	for k, v in pairs(snap.m) do spec.masterySelections[k] = v end
	if #missing > 0 then
		-- nodes of a cluster jewel that was cut off: PoB re-creates them from this list
		for _, id in ipairs(missing) do table.insert(spec.allocSubgraphNodes, id) end
		spec:BuildClusterJewelGraphs()
	else
		spec:BuildAllDependsAndPaths()
	end
end
search.snapshot, search.restore = snapshot, restore

-- Every group of points that can be taken out together without cutting anything else off.
local function removable(maxPoints)
	local calc, base = build.calcsTab:GetMiscCalculator()
	local s0, list = score(base), {}
	for _, node in pairs(build.spec.allocNodes) do
		if plain(node) and node.depends and #node.depends <= maxPoints then
			local set, points, ok, names, gone = {}, 0, true, {}, {}
			for _, d in ipairs(node.depends) do
				-- keystones define the build; they are neither removed nor added
				if not plain(d) or d.type == "Keystone" or (search.protect and search.protect[d.id]) then ok = false break end
				gone[#gone + 1] = d
				set[d] = true
				if d.type ~= "Mastery" then points = points + 1 end
				if d.type == "Notable" or d.type == "Keystone" then names[#names + 1] = d.dn end
			end
			if ok and points > 0 then
				local o = calc({ removeNodes = set }, false)
				search.calcs = (search.calcs or 0) + 1
				local t = taste(gone)
				local loss = s0 - score(o) / liking(t)
				-- Without the model: a notable whose removal changes nothing is one the calculator cannot see
				-- (leech, extra projectiles, utility). A top player took it for a reason, so it is not free.
				if search.taste or not (#names > 0 and math.abs(loss) < s0 * 1e-6) then
					list[#list + 1] = { node = node, points = points, loss = loss / points, names = names, taste = t }
				end
			end
		end
	end
	table.sort(list, function(a, b) return a.loss < b.loss end)
	return list
end

-- Spend up to `points` on whatever raises the score most per point, one pick at a time.
local function spend(points, skip)
	local picked, liked = {}, 0
	-- first only the shortlist and only gains; when that finds nothing, the last few points go to the
	-- best of all nearby nodes, even one PoB sees as zero (a point left unspent helps nobody)
	local wide = false
	while points > 0 do
		local calc, base = build.calcsTab:GetMiscCalculator()
		local s0, p0 = score(base), problems(base)
		search.calcs = (search.calcs or 0) + 1
		local best, bestGain
		for _, node in pairs(build.spec.nodes) do
			if not node.alloc and plain(node) and node.type ~= "Mastery" and node.path and node.pathDist
				and node.pathDist <= points and not skip[node.id]
				and (wide or not search.shortlist or search.shortlist[node.id])
				and (node.type == "Notable" or (node.type == "Normal" and node.pathDist == 1)) then
				local add = {}
				for _, p in ipairs(node.path) do add[p] = true end
				local o = calc({ addNodes = add }, false)
				search.calcs = search.calcs + 1
				local gain = (score(o) * liking(taste(node.path)) - s0) / node.pathDist
				-- "not worse" allows for rounding: a node that changes nothing can come out a hair under s0
				local enough = gain > 0 or (wide and score(o) >= s0 * (1 - 1e-9))
				if problems(o) <= p0 and enough and (not bestGain or gain > bestGain) then best, bestGain = node, gain end
			end
		end
		if not best and not wide then
			wide = true
		elseif not best then
			break
		else
			points = points - best.pathDist
			picked[#picked + 1] = best.dn
			liked = liked + taste(best.path)
			build.spec:AllocNode(best)
			recalc()
		end
	end
	return picked, liked
end

-- One round: take out the least useful points, spend them again, keep the result only if the score rose.
function search.round(dpsWeight, ehpWeight, maxPoints, tries)
	W.dps, W.ehp = dpsWeight or 1, ehpWeight or 1
	maxPoints, tries = maxPoints or 5, tries or 6
	recalc()
	local before = build.calcsTab.mainOutput
	local s0, p0 = score(before), problems(before)
	if s0 <= 0 then return dkjson.encode({ error = "nothing to score" }) end
	-- The newest undo state is the tree as it is now, but the one PoB makes while loading a build is
	-- taken before the cluster jewel nodes exist and lacks them. Take it again, so "undo everything" is complete.
	if build.spec.undo and build.spec.undo[1] then build.spec.undo[1] = build.spec:CreateUndoState() end
	local list, tried = removable(maxPoints), 0
	for i = 1, math.min(tries, #list) do
		local cand = list[i]
		tried = tried + 1
		local saved = snapshot()
		local usedBefore = build.spec:CountAllocNodes()
		local skip = {}
		for _, d in ipairs(cand.node.depends) do skip[d.id] = true end
		build.spec:DeallocNode(cand.node)
		recalc()
		local picked, liked = spend(cand.points, skip)
		-- what a pick really costs can differ from what its path said (shared path nodes, a mastery that
		-- went with the removal): count what is free now and spend that too, so no point is left over
		local free = usedBefore - build.spec:CountAllocNodes()
		if free > 0 then
			local more, liked2 = spend(free, skip)
			for _, name in ipairs(more) do picked[#picked + 1] = name end
			liked = liked + liked2
		end
		local after = build.calcsTab.mainOutput
		local s1 = score(after)
		local felt = s1 * liking(liked - cand.taste)   -- the PoB score with the taste bonus
		-- never end up with more points than before (re-pathing can make a pick cost more than it said)
		-- taste protects what players value, but a change is only made when PoB's own score does not fall
		if felt > s0 * 1.001 and s1 >= s0 and problems(after) <= p0 and #picked > 0 and build.spec:CountAllocNodes() <= usedBefore then
			-- PoB remembers every cluster jewel node that was ever allocated and its undo allocates them all
			-- again, also the ones taken out here (Ctrl+Z then showed more points than the build has).
			-- Keep that list to what is allocated now, so each undo step is exactly the tree of that step.
			local spec, kept = build.spec, {}
			for _, id in ipairs(spec.allocExtendedNodes or {}) do
				if spec.allocNodes[id] then kept[#kept + 1] = id end
			end
			spec.allocExtendedNodes = kept
			spec:AddUndoState()
			return dkjson.encode({ improved = true, removed = cand.names, points = cand.points, added = picked,
				gainPct = (felt / s0 - 1) * 100, pobPct = (s1 / s0 - 1) * 100, tasteChange = liked - cand.taste,
				dps = dpsOf(after), ehp = ehpOf(after), tried = tried })
		end
		restore(saved)
		recalc()
	end
	return dkjson.encode({ improved = false, tried = tried })
end

-- ---------------------------------------------------------------------------
-- Material for learning: for the build as it stands, what every single change would do.
-- ---------------------------------------------------------------------------
local function delta(new, old)
	if old <= 0 then return 0 end
	if new <= 0 then return -5 end
	return math.max(-5, math.min(5, math.log(new / old)))
end

function search.scan(maxPoints)
	maxPoints = maxPoints or 6
	recalc()
	local calc, base = build.calcsTab:GetMiscCalculator()
	local d0, e0, p0 = dpsOf(base), ehpOf(base), problems(base)
	local alloc = {}
	for id, node in pairs(build.spec.allocNodes) do
		if node.type ~= "ClassStart" and node.type ~= "AscendClassStart" then alloc[#alloc + 1] = id end
	end
	local adds, removes = {}, {}
	for id, node in pairs(build.spec.nodes) do
		if not node.alloc and plain(node) and node.type ~= "Mastery" and node.path and node.pathDist
			and node.pathDist <= maxPoints and (node.type ~= "Normal" or node.pathDist <= 2) then
			local add = {}
			for _, p in ipairs(node.path) do add[p] = true end
			local o = calc({ addNodes = add }, false)
			adds[#adds + 1] = { id = id, pts = node.pathDist, d = delta(dpsOf(o), d0), e = delta(ehpOf(o), e0),
				bad = problems(o) > p0 or nil }
		end
	end
	for id, node in pairs(build.spec.allocNodes) do
		if plain(node) and node.depends and #node.depends <= maxPoints then
			local set, points, ok = {}, 0, true
			for _, dep in ipairs(node.depends) do
				if not plain(dep) then ok = false break end
				set[dep] = true
				if dep.type ~= "Mastery" then points = points + 1 end
			end
			if ok and points > 0 then
				local o = calc({ removeNodes = set }, false)
				removes[#removes + 1] = { id = id, pts = points, d = delta(dpsOf(o), d0), e = delta(ehpOf(o), e0),
					bad = problems(o) > p0 or nil }
			end
		end
	end
	local weapons = {}
	for _, name in ipairs({ "Weapon 1", "Weapon 2" }) do
		local slot = build.itemsTab.slots[name]
		local item = slot and build.itemsTab.items[slot.selItemId]
		weapons[#weapons + 1] = item and item.type or "None"
	end
	local skill = build.calcsTab.mainEnv and build.calcsTab.mainEnv.player.mainSkill
	return dkjson.encode({ class = build.spec.curClassName, ascendancy = build.spec.curAscendClassName,
		skill = skill and skill.activeEffect.grantedEffect.name or "?", weapons = weapons, level = build.characterLevel,
		dps = d0, ehp = e0, alloc = alloc, adds = adds, removes = removes })
end

-- Take some points out at random, so the same build can be looked at in many unfinished states.
function search.perturb(points, seed)
	math.randomseed(seed or 1)
	local guard = 0
	while points > 0 and guard < 200 do
		guard = guard + 1
		local pool = {}
		for _, node in pairs(build.spec.allocNodes) do
			if plain(node) and node.depends and #node.depends <= math.min(points, 4) then
				local ok = true
				for _, dep in ipairs(node.depends) do if not plain(dep) then ok = false break end end
				if ok then pool[#pool + 1] = node end
			end
		end
		if #pool == 0 then break end
		table.sort(pool, function(a, b) return a.id < b.id end)
		local node = pool[math.random(#pool)]
		local n = 0
		for _, dep in ipairs(node.depends) do if dep.type ~= "Mastery" then n = n + 1 end end
		build.spec:DeallocNode(node)
		points = points - math.max(n, 1)
	end
	recalc()
	return "true"
end

-- Names and kinds of every node, so reports can show names instead of numbers.
function search.node_table()
	local t = {}
	for id, node in pairs(build.spec.nodes) do
		if plain(node) and node.dn then t[tostring(id)] = { name = node.dn, type = node.type } end
	end
	return dkjson.encode(t)
end

-- What the model needs to know about the build as it stands, without calculating anything.
function search.describe(maxPoints)
	maxPoints = maxPoints or 6
	local alloc, adds, notables = {}, {}, {}
	for id, node in pairs(build.spec.allocNodes) do
		if node.type ~= "ClassStart" and node.type ~= "AscendClassStart" then alloc[#alloc + 1] = id end
		if plain(node) and node.type == "Notable" then notables[#notables + 1] = id end
	end
	for id, node in pairs(build.spec.nodes) do
		if not node.alloc and plain(node) and node.type ~= "Mastery" and node.path
			and node.pathDist and node.pathDist <= maxPoints and (node.type ~= "Normal" or node.pathDist <= 2) then
			adds[#adds + 1] = { id = id, pts = node.pathDist, notable = node.type == "Notable" or nil }
		end
	end
	local weapons = {}
	for _, name in ipairs({ "Weapon 1", "Weapon 2" }) do
		local slot = build.itemsTab.slots[name]
		local item = slot and build.itemsTab.items[slot.selItemId]
		weapons[#weapons + 1] = item and item.type or "None"
	end
	local o = build.calcsTab.mainOutput
	local skill = build.calcsTab.mainEnv and build.calcsTab.mainEnv.player.mainSkill
	return dkjson.encode({ ascendancy = build.spec.curAscendClassName, weapons = weapons,
		skill = skill and skill.activeEffect.grantedEffect.name or "?", dps = dpsOf(o), ehp = ehpOf(o),
		alloc = alloc, adds = adds, notables = notables })
end

-- Hand over the model's advice: ids that must stay, and ids worth trying (nil = try everything).
function search.advise(protectJson, shortlistJson, tasteJson)
	search.protect, search.shortlist, search.taste = nil, nil, nil
	if tasteJson then
		search.taste = {}
		for id, t in pairs(dkjson.decode(tasteJson)) do search.taste[tonumber(id)] = t end
	end
	if protectJson then
		search.protect = {}
		for _, id in ipairs(dkjson.decode(protectJson)) do search.protect[id] = true end
	end
	if shortlistJson then
		search.shortlist = {}
		for _, id in ipairs(dkjson.decode(shortlistJson)) do search.shortlist[id] = true end
	end
	return "true"
end

function search.take_calcs()
	local n = search.calcs or 0
	search.calcs = 0
	return tostring(n)
end

-- ---------------------------------------------------------------------------
-- Support gems of the main skill: try other supports, keep a swap when the score rises.
-- ---------------------------------------------------------------------------
local PRICEY = { "^Awakened ", "^Enlighten", "^Empower", "^Enhance" }  -- left out until prices are in
-- supports that change how the skill is played (placed, thrown, triggered), not how strong it is
local PLAYSTYLE = { "Mine", "Trap", "Totem", "Trigger", "Ballista", "Brand" }
local PLAYSTYLE_NAMES = { "^Cast ", "Spellslinger", "^Barrage", "^Unleash", "^Arcanist", "Kinetic Instability" }

local function fullCalc()
	local ok, out = pcall(function() return build.calcsTab.calcs.getMiscCalculator(build)({}, false) end)
	search.calcs = (search.calcs or 0) + 1
	return ok and out or nil
end

local function gemTaste(list)
	local t = 0
	if not search.gemTaste then return 0 end
	for _, g in ipairs(list) do
		if g.enabled ~= false then t = t + (search.gemTaste[g.nameSpec] or -0.5) end
	end
	return t
end
-- players' choice of supports is a strong signal, so it weighs more than for passives
local function gemLiking(t) return math.exp((search.gemBeta or 1.0) * t) end

local function allowed(g)
	-- search.priced: the caller looks every suggestion up on the trade site, so expensive gems may be named
	if not search.priced then
		for _, pat in ipairs(PRICEY) do if g.name:find(pat) then return false end end
	end
	for _, pat in ipairs(PLAYSTYLE_NAMES) do if g.name:find(pat) then return false end end
	local tags = g.tagString or ""
	for _, t in ipairs(PLAYSTYLE) do if tags:find(t) then return false end end
	-- with players' choices known, only supports at least 1 in 20 of them link to this skill
	if search.gemTaste and (search.gemTaste[g.name] or -0.5) < -0.45 then return false end
	return true
end

local function newGem(g, level, quality)
	return { nameSpec = g.name, gemId = g.id, skillId = g.grantedEffectId, level = level or g.naturalMaxLevel or 20,
		quality = quality or 20, enabled = true, enableGlobal1 = true, enableGlobal2 = true, count = 1 }
end

function search.gem_round(dpsWeight, ehpWeight, tasteJson, top)
	W.dps, W.ehp = dpsWeight or 1, ehpWeight or 1
	if tasteJson then search.gemTaste = dkjson.decode(tasteJson) end
	top = top or 10
	local group = build.skillsTab.socketGroupList[build.mainSocketGroup]
	if not group then return dkjson.encode({ error = "no main group" }) end
	local saved = group.gemList
	local function try(list)
		group.gemList = list
		build.skillsTab:ProcessSocketGroup(group)
		local o = fullCalc()
		if not o then return nil, nil end
		return score(o) * gemLiking(gemTaste(list)), o
	end
	local base = fullCalc()
	local s0, p0 = score(base) * gemLiking(gemTaste(saved)), problems(base)
	local pob0 = score(base)
	local present = {}
	for _, g in ipairs(saved) do present[g.nameSpec] = true end
	-- 1. every support added on its own, to find the few worth trying in a real slot
	local ranked = {}
	for _, g in pairs(build.data.gems) do
		local ge = g.grantedEffect
		if ge and ge.support and not ge.hideFromGemList and not present[g.name] and allowed(g) then
			local list = {}
			for i, x in ipairs(saved) do list[i] = x end
			list[#list + 1] = newGem(g)
			local s = try(list)
			if s and s > s0 then ranked[#ranked + 1] = { g = g, s = s } end
		end
	end
	table.sort(ranked, function(a, b) return a.s > b.s end)
	-- 2. put each of the best few in the place of each support the skill has now
	local best, bestS, bestOut, bestAt
	for i, old in ipairs(saved) do
		local ge = old.gemData and old.gemData.grantedEffect
		if ge and ge.support and old.enabled ~= false then
			for k = 1, math.min(top, #ranked) do
				local list = {}
				for j, x in ipairs(saved) do list[j] = x end
				list[i] = newGem(ranked[k].g, nil, old.quality)
				local s, o = try(list)
				if s and o and problems(o) <= p0 and score(o) > pob0 * 1.001 and (not bestS or s > bestS) then
					best, bestS, bestOut, bestAt = list, s, o, i
				end
			end
		end
	end
	if best and bestS > s0 * 1.001 then
		local was = saved[bestAt].nameSpec
		group.gemList = best
		build.skillsTab:ProcessSocketGroup(group)
		recalc()
		return dkjson.encode({ improved = true, removed = { was }, added = { best[bestAt].nameSpec }, points = 0,
			gainPct = (bestS / s0 - 1) * 100, pobPct = (score(bestOut) / pob0 - 1) * 100, dps = dpsOf(bestOut), ehp = ehpOf(bestOut) })
	end
	group.gemList = saved
	build.skillsTab:ProcessSocketGroup(group)
	recalc()
	return dkjson.encode({ improved = false, tried = #ranked })
end

-- ---------------------------------------------------------------------------
-- Suggestions that cost money: other unique items and other support gems.
-- Nothing is changed here. The caller gets a list, asks the trade site what each one costs
-- at that moment, and the player decides (search.apply_item / search.apply_gem).
-- ---------------------------------------------------------------------------
local GEAR_SLOTS = { "Weapon 1", "Weapon 2", "Helmet", "Body Armour", "Gloves", "Boots", "Amulet", "Ring 1", "Ring 2", "Belt",
	"Flask 1", "Flask 2", "Flask 3", "Flask 4", "Flask 5" }

local function uniqueTitle(item)
	return ((item.title or item.name or ""):gsub("^Foulborn ", ""))
end

local function waitForItems()
	local guard = 0
	while main.uniqueDB and (main.uniqueDB.loading or (main.rareDB and main.rareDB.loading)) and guard < 2000 do
		runCallback("OnFrame")
		guard = guard + 1
	end
end

-- the most gems one skill has in this slot: an item for it needs that many linked sockets
local function linksIn(slotName)
	local n = 0
	for _, g in ipairs(build.skillsTab.socketGroupList) do
		if g.slot == slotName and g.enabled ~= false and #g.gemList > n then n = #g.gemList end
	end
	return math.min(n, 6)
end

-- likedJson: { [unique name] = share of top players who wear it }. Only those are tried: PoB's numbers
-- alone would name items that change how the build is played.
function search.gear_options(dpsWeight, ehpWeight, likedJson, top)
	W.dps, W.ehp = dpsWeight or 1, ehpWeight or 1
	local liked = likedJson and dkjson.decode(likedJson) or nil
	waitForItems()
	recalc()
	local calc, base = build.calcsTab:GetMiscCalculator()
	local s0, p0 = score(base), problems(base)
	if s0 <= 0 then return dkjson.encode({ error = "nothing to score" }) end
	local bestBy = {}
	for _, slotName in ipairs(GEAR_SLOTS) do
		local slot = build.itemsTab.slots[slotName]
		local cur = slot and build.itemsTab.items[slot.selItemId]
		if slot then
			for _, item in pairs(main.uniqueDB.list) do
				local title = uniqueTitle(item)
				if (not liked or liked[title]) and not (cur and uniqueTitle(cur) == title)
					and build.itemsTab:IsItemValidForSlot(item, slotName) then
					local ok, o = pcall(calc, { repSlotName = slotName, repItem = item }, false)
					search.calcs = (search.calcs or 0) + 1
					if ok and o and problems(o) <= p0 then
						local s = score(o)
						if s > s0 * 1.005 and (not bestBy[title] or s > bestBy[title].s) then
							bestBy[title] = { s = s, kind = "item", slot = slotName, name = title, base = item.baseName,
								was = cur and (cur.title or cur.name) or nil, wasRarity = cur and cur.rarity or nil,
								pobPct = (s / s0 - 1) * 100, dps = dpsOf(o), ehp = ehpOf(o),
								dpsPct = (dpsOf(o) / math.max(dpsOf(base), 1) - 1) * 100,
								ehpPct = (ehpOf(o) / math.max(ehpOf(base), 1) - 1) * 100,
								links = linksIn(slotName), share = liked and liked[title] or nil }
						end
					end
				end
			end
		end
	end
	local list = {}
	for _, v in pairs(bestBy) do list[#list + 1] = v end
	table.sort(list, function(a, b) return a.s > b.s end)
	local out = {}
	for i = 1, math.min(top or 12, #list) do list[i].s = nil out[i] = list[i] end
	return dkjson.encode({ options = out, dps = dpsOf(base), ehp = ehpOf(base) }, { empty_table_as_array = true })
end

-- Wear an item given as text (a rare from the trade site) for good.
function search.apply_text(slotName, text)
	local slot = build.itemsTab.slots[slotName]
	local ok, item = pcall(function() return new("Item"):Item(text) end)
	if not slot or not ok or not item or not item.base or not build.itemsTab:IsItemValidForSlot(item, slotName) then
		return dkjson.encode({ error = "item not usable" })
	end
	local saved = item.clusterJewel and snapshot()
	build.itemsTab:AddItem(item, true)
	slot:SetSelItemId(item.id)
	build.itemsTab:PopulateSlots()
	if saved then restore(saved) end   -- keep what was allocated in and behind the cluster jewel
	build.itemsTab:AddUndoState()
	recalc()
	local o = build.calcsTab.mainOutput
	return dkjson.encode({ ok = true, dps = dpsOf(o), ehp = ehpOf(o) })
end

function search.apply_item(slotName, title)
	waitForItems()
	local slot = build.itemsTab.slots[slotName]
	if not slot then return dkjson.encode({ error = "unknown slot" }) end
	for _, item in pairs(main.uniqueDB.list) do
		if uniqueTitle(item) == title and build.itemsTab:IsItemValidForSlot(item, slotName) then
			local made = new("Item"):Item(item.raw)
			build.itemsTab:AddItem(made, true)
			slot:SetSelItemId(made.id)
			build.itemsTab:PopulateSlots()
			build.itemsTab:AddUndoState()
			recalc()
			local o = build.calcsTab.mainOutput
			return dkjson.encode({ ok = true, dps = dpsOf(o), ehp = ehpOf(o) })
		end
	end
	return dkjson.encode({ error = "item not found" })
end

-- Other supports for the main skill: for each promising one, the support it would best replace.
-- Supports taken for what Path of Building does not put a number on: how much of the screen a skill covers,
-- how it is delivered (totem, trap, mine, trigger), what it costs, how life comes back. PoB sees them as worth
-- little or as a loss ("less damage"), so the search would always swap them for damage. They are never the gem
-- a suggestion throws out. Names without "Support" and without "Awakened".
local UTILITY = {}
for _, n in ipairs({
	"Returning Projectiles", "Greater Multiple Projectiles", "Multiple Projectiles", "Chain", "Greater Chain", "Fork", "Greater Fork",
	"Pierce", "Volley", "Greater Volley", "Increased Area of Effect", "Faster Projectiles", "Melee Splash", "Ancestral Call",
	"Arrow Nova", "Spell Cascade", "Windburst",
	"Life Leech", "Energy Leech", "Mana Leech", "Life Gain on Hit", "Lifetap", "Arrogance",
	"Spell Totem", "Ballista Totem", "Multiple Totems", "Trap", "Blastchain Mine", "High-Impact Mine", "Locus Mine", "Multiple Traps",
	"Cluster Traps", "Minefield", "Charged Mines", "Cast On Critical Strike", "Cast when Damage Taken", "Cast on Melee Kill",
	"Cast while Channelling", "Cast While Channelling", "Cast when Stunned", "Cast on Death", "Cast on Ward Break", "Automation",
	"Hextouch", "Mark On Hit", "Manaforged Arrows", "Focused Ballista", "Eternal Blessing", "Divine Blessing", "Blasphemy",
	"Cursed Ground", "Generosity", "Guardian's Blessing",
	"Culling Strike", "Item Rarity", "Blind", "Knockback", "Stun", "Chance to Flee" }) do UTILITY[n] = true end
local function utility(name)
	return name and UTILITY[(name:gsub(" Support$", ""):gsub("^Awakened ", ""))] or false
end
search.is_utility = utility

local function usedBy(name)   -- share of this skill's top players with this support; 0 when unknown
	local t = search.gemTaste and name and (search.gemTaste[name] or search.gemTaste[(name:gsub(" Support$", ""))])
	return t and (t + 0.5) or 0
end

function search.gem_options(dpsWeight, ehpWeight, tasteJson, top)
	W.dps, W.ehp = dpsWeight or 1, ehpWeight or 1
	-- always set: without a table for this skill, the one of the build looked at before must not be used
	search.gemTaste = tasteJson and dkjson.decode(tasteJson) or nil
	top = top or 8
	local group = build.skillsTab.socketGroupList[build.mainSocketGroup]
	if not group then return dkjson.encode({ options = {} }, { empty_table_as_array = true }) end
	local saved = group.gemList
	local function try(list)
		group.gemList = list
		build.skillsTab:ProcessSocketGroup(group)
		return fullCalc()
	end
	local base = fullCalc()
	if not base or score(base) <= 0 then return dkjson.encode({ error = "nothing to score" }) end
	local s0, p0 = score(base), problems(base)
	local present = {}
	for _, g in ipairs(saved) do present[g.nameSpec] = true end
	-- a support whose removal costs PoB's score nothing does something PoB cannot see, or nothing at all:
	-- the suggestion to replace it says so (unseen), and the player decides
	local unseen = {}
	for i, old in ipairs(saved) do
		local ge = old.gemData and old.gemData.grantedEffect
		if ge and ge.support and old.enabled ~= false then
			local list = {}
			for j, x in ipairs(saved) do if j ~= i then list[#list + 1] = x end end
			local o = try(list)
			unseen[i] = o and score(o) >= s0 * 0.995 or false
		end
	end
	search.priced = true
	local ranked = {}
	for _, g in pairs(build.data.gems) do
		local ge = g.grantedEffect
		if ge and ge.support and not ge.hideFromGemList and not present[g.name] and allowed(g) then
			local list = {}
			for i, x in ipairs(saved) do list[i] = x end
			list[#list + 1] = newGem(g)
			local o = try(list)
			if o and score(o) > s0 then ranked[#ranked + 1] = { g = g, s = score(o) } end
		end
	end
	search.priced = nil
	table.sort(ranked, function(a, b) return a.s > b.s end)
	local out = {}
	for k = 1, math.min(top, #ranked) do
		local g, best = ranked[k].g
		for i, old in ipairs(saved) do
			local ge = old.gemData and old.gemData.grantedEffect
			-- PoB cannot value everything a support does (Returning Projectiles: clear speed). One that a good
			-- share of this skill's top players use is not thrown out for one that fewer of them use.
			local shareOld, shareNew = usedBy(old.nameSpec), usedBy(g.name)
			if ge and ge.support and old.enabled ~= false and not utility(old.nameSpec)
				and not (shareOld >= 0.3 and shareOld > shareNew) then
				local list = {}
				for j, x in ipairs(saved) do list[j] = x end
				list[i] = newGem(g, nil, old.quality)
				local o = try(list)
				if o and problems(o) <= p0 and score(o) > s0 * 1.005 and (not best or score(o) > best.s) then
					best = { s = score(o), kind = "gem", name = g.name, was = old.nameSpec, level = list[i].level,
						pobPct = (score(o) / s0 - 1) * 100, dps = dpsOf(o), ehp = ehpOf(o),
						dpsPct = (dpsOf(o) / math.max(dpsOf(base), 1) - 1) * 100,
						ehpPct = (ehpOf(o) / math.max(ehpOf(base), 1) - 1) * 100,
						share = search.gemTaste and search.gemTaste[g.name] and (search.gemTaste[g.name] + 0.5) or nil,
						unseen = unseen[i] or nil }
				end
			end
		end
		if best then out[#out + 1] = best end
	end
	group.gemList = saved
	build.skillsTab:ProcessSocketGroup(group)
	recalc()
	table.sort(out, function(a, b) return a.s > b.s end)
	for _, v in ipairs(out) do v.s = nil end
	return dkjson.encode({ options = out }, { empty_table_as_array = true })
end

function search.apply_gem(was, name)
	local group = build.skillsTab.socketGroupList[build.mainSocketGroup]
	local found
	for _, g in pairs(build.data.gems) do if g.name == name then found = g break end end
	if not group or not found then return dkjson.encode({ error = "gem not found" }) end
	for i, old in ipairs(group.gemList) do
		if old.nameSpec == was then
			local list = {}
			for j, x in ipairs(group.gemList) do list[j] = x end
			list[i] = newGem(found, nil, old.quality)
			group.gemList = list
			build.skillsTab:ProcessSocketGroup(group)
			build.skillsTab:AddUndoState()
			recalc()
			local o = build.calcsTab.mainOutput
			return dkjson.encode({ ok = true, dps = dpsOf(o), ehp = ehpOf(o) })
		end
	end
	return dkjson.encode({ error = "the gem to replace is not in the main skill" })
end

-- ---------------------------------------------------------------------------
-- Trying an item for real. The quick calculation above (repItem) leaves out what an item only does
-- once it is worn, such as the skill it grants (Lost Unity's Herald: quick -5.8% damage, worn -3.3%).
-- So the few suggestions that are shown are put on, calculated and taken off again.
-- ---------------------------------------------------------------------------
local function putOn(slotName, item)
	local tab = build.itemsTab
	local slot = tab.slots[slotName]
	local old = slot.selItemId
	-- another cluster jewel rebuilds its part of the tree and PoB drops what was allocated behind it:
	-- the allocation is put back, both when the jewel goes in and when it comes out
	local saved = item.clusterJewel and snapshot()
	tab:AddItem(item, true)
	slot:SetSelItemId(item.id)
	tab:PopulateSlots()
	if saved then restore(saved) end
	return function()   -- take it off again
		slot:SetSelItemId(old)
		tab:DeleteItem(item, true)
		tab:PopulateSlots()
		if saved then restore(saved) end
	end
end

local function uniqueFor(slotName, title)
	for _, item in pairs(main.uniqueDB.list) do
		if uniqueTitle(item) == title and build.itemsTab:IsItemValidForSlot(item, slotName) then return item end
	end
end

local function numbers(o, base)
	return { pobPct = (score(o) / score(base) - 1) * 100, dps = dpsOf(o), ehp = ehpOf(o),
		dpsPct = (dpsOf(o) / math.max(dpsOf(base), 1) - 1) * 100, ehpPct = (ehpOf(o) / math.max(ehpOf(base), 1) - 1) * 100 }
end

local function copyInto(t, from) for k, v in pairs(from) do t[k] = v end return t end

-- An item given as text (a rare found on the trade site, rebuilt in PoB's format): worn, calculated, taken off.
function search.try_text(dpsWeight, ehpWeight, slotName, text)
	W.dps, W.ehp = dpsWeight or 1, ehpWeight or 1
	local ok, item = pcall(function() return new("Item"):Item(text) end)
	if not ok or not item or not item.base then return dkjson.encode({ error = "could not read the item" }) end
	if not build.itemsTab:IsItemValidForSlot(item, slotName) then return dkjson.encode({ error = "does not fit the slot" }) end
	recalc()
	local base = build.calcsTab.mainOutput
	local s0, p0 = score(base), problems(base)
	local b = { dps = dpsOf(base), ehp = ehpOf(base) }
	local saved = item.clusterJewel and snapshot()   -- see cluster_options
	local off = putOn(slotName, item)
	if saved then restore(saved) end
	recalc()
	local o = build.calcsTab.mainOutput
	local r = { pobPct = (score(o) / s0 - 1) * 100, dps = dpsOf(o), ehp = ehpOf(o), problems = problems(o) > p0,
		dpsPct = (dpsOf(o) / math.max(b.dps, 1) - 1) * 100, ehpPct = (ehpOf(o) / math.max(b.ehp, 1) - 1) * 100 }
	off()
	if saved then restore(saved) end
	recalc()
	return dkjson.encode(r)
end

-- For the unique items that will be shown: the real numbers when worn, and what its rolls do.
-- A unique's modifiers come in ranges ("+(10-20)% to all Elemental Resistances"); for each range the
-- score is calculated at the lowest and the highest roll, so the player can be told which one to look at.
function search.unique_details(dpsWeight, ehpWeight, slotName, title)
	W.dps, W.ehp = dpsWeight or 1, ehpWeight or 1
	waitForItems()
	local db = uniqueFor(slotName, title)
	if not db then return dkjson.encode({ error = "item not found" }) end
	recalc()
	local base = build.calcsTab.mainOutput
	local s0, p0 = score(base), problems(base)
	local b = { dps = dpsOf(base), ehp = ehpOf(base) }
	local function worn(item)
		local off = putOn(slotName, item)
		recalc()
		local o = build.calcsTab.mainOutput
		local r = { s = score(o), dps = dpsOf(o), ehp = ehpOf(o), bad = problems(o) > p0 }
		off()
		return r
	end
	local function make(rangeFor)
		local item = new("Item"):Item(db.raw)
		for _, list in ipairs({ item.explicitModLines, item.implicitModLines }) do
			for _, l in ipairs(list) do
				if l.range then l.range = rangeFor(l) end
			end
		end
		item:BuildAndParseRaw()
		return item
	end
	local mid = worn(make(function() return 0.5 end))
	local low = worn(make(function() return 0 end))
	local high = worn(make(function() return 1 end))
	local out = { pobPct = (mid.s / s0 - 1) * 100, dps = mid.dps, ehp = mid.ehp, problems = mid.bad,
		dpsPct = (mid.dps / math.max(b.dps, 1) - 1) * 100, ehpPct = (mid.ehp / math.max(b.ehp, 1) - 1) * 100,
		lowPct = (low.s / s0 - 1) * 100, highPct = (high.s / s0 - 1) * 100, rolls = {} }
	-- which single range matters: that one at its lowest and highest, the others in the middle
	local probe = new("Item"):Item(db.raw)
	for _, l in ipairs(probe.explicitModLines) do
		local variantOk = not l.variantList or not probe.variant or l.variantList[probe.variant]
		if l.range and variantOk and l.line:find("%(%-?[%d%.]+%-%-?[%d%.]+%)") then
			local key = l.line
			local lo = worn(make(function(x) return x.line == key and 0 or 0.5 end))
			local hi = worn(make(function(x) return x.line == key and 1 or 0.5 end))
			local spread = math.abs(hi.s - lo.s) / s0 * 100
			if spread >= 0.3 then
				local _, ranges = l.line:gsub("%(%-?[%d%.]+%-%-?[%d%.]+%)", "")
				out.rolls[#out.rolls + 1] = { line = l.line, ranges = ranges, spread = spread,
					lowPct = (lo.s / s0 - 1) * 100, highPct = (hi.s / s0 - 1) * 100,
					-- the roll in the middle, as the game would write it, and the pattern the trade site searches by
					want = itemLib.applyRange(l.line, 0.5, l.valueScalar or 1),
					best = itemLib.applyRange(l.line, lo.s <= hi.s and 1 or 0, l.valueScalar or 1),
					higherIsBetter = lo.s <= hi.s,
					stat = (l.line:gsub("%(%-?[%d%.]+%-%-?[%d%.]+%)", "#"):gsub("%d+%.?%d*", "#")) }
			end
		end
	end
	table.sort(out.rolls, function(a, c) return a.spread > c.spread end)
	recalc()
	return dkjson.encode(out)
end

-- ---------------------------------------------------------------------------
-- Several purchases together. What two changes do together is not the sum of what each does alone
-- (the second resistance ring is worth less than the first), so the set is built one step at a time:
-- put on the best one that still fits the money, calculate everything again with it on, repeat.
-- options: the priced suggestions ({kind, slot, name, was, text, chaos}). Everything is undone at the end.
-- ---------------------------------------------------------------------------
local function applyOption(o)
	if o.kind == "gem" then
		local group = build.skillsTab.socketGroupList[build.mainSocketGroup]
		local found
		for _, g in pairs(build.data.gems) do if g.name == o.name then found = g break end end
		if not group or not found then return nil end
		local saved = group.gemList
		for i, old in ipairs(saved) do
			if old.nameSpec == o.was then
				local list = {}
				for j, x in ipairs(saved) do list[j] = x end
				list[i] = newGem(found, nil, old.quality)
				group.gemList = list
				build.skillsTab:ProcessSocketGroup(group)
				return function()
					group.gemList = saved
					build.skillsTab:ProcessSocketGroup(group)
				end
			end
		end
		return nil
	end
	local item
	if o.text then
		local ok, made = pcall(function() return new("Item"):Item(o.text) end)
		item = ok and made and made.base and made or nil
	else
		local db = uniqueFor(o.slot, o.name)
		item = db and new("Item"):Item(db.raw) or nil
	end
	if not item or not build.itemsTab:IsItemValidForSlot(item, o.slot) then return nil end
	return putOn(o.slot, item)
end

function search.bundle(dpsWeight, ehpWeight, optionsJson, budget)
	W.dps, W.ehp = dpsWeight or 1, ehpWeight or 1
	local options = dkjson.decode(optionsJson)
	waitForItems()
	recalc()
	local base = build.calcsTab.mainOutput
	local sBase, pBase = score(base), problems(base)
	if sBase <= 0 then return dkjson.encode({ error = "nothing to score" }) end
	local baseDps, baseEhp = dpsOf(base), ehpOf(base)
	local function place(o) return o.kind == "gem" and ("gem:" .. tostring(o.was)) or o.slot end
	local function run(byValue)
		local left, undo, taken, steps, cost = budget, {}, {}, {}, 0
		local sNow, last = sBase, base
		while #steps < 6 do
			local best, bestMetric, bestS
			for i, o in ipairs(options) do
				if o.chaos and not taken[place(o)] and (not left or o.chaos <= left) then
					local off = applyOption(o)
					if off then
						recalc()
						local out = build.calcsTab.mainOutput
						local sNew, bad = score(out), problems(out) > pBase
						off()
						local gain = sNew / sNow - 1
						local metric = byValue and gain / math.max(o.chaos, 1) or gain
						if not bad and gain > 0.005 and (not bestMetric or metric > bestMetric) then
							best, bestMetric, bestS = i, metric, sNew
						end
					end
				end
			end
			if not best then break end
			local o = options[best]
			undo[#undo + 1] = applyOption(o)
			recalc()
			last = build.calcsTab.mainOutput
			taken[place(o)] = true
			cost = cost + o.chaos
			if left then left = left - o.chaos end
			steps[#steps + 1] = { index = best - 1, stepPct = (bestS / sNow - 1) * 100, totalPct = (bestS / sBase - 1) * 100 }
			sNow = bestS
		end
		local r = { steps = steps, cost = cost, pobPct = (sNow / sBase - 1) * 100, dps = dpsOf(last), ehp = ehpOf(last),
			dpsPct = (dpsOf(last) / math.max(baseDps, 1) - 1) * 100, ehpPct = (ehpOf(last) / math.max(baseEhp, 1) - 1) * 100 }
		for i = #undo, 1, -1 do undo[i]() end
		recalc()
		return r
	end
	local a = run(false)
	if budget then   -- with a limit, also try "most gain per chaos first" and keep the better set
		local b = run(true)
		if b.pobPct > a.pobPct + 0.01 then a = b end
	end
	return dkjson.encode(a, { empty_table_as_array = true })
end

-- ---------------------------------------------------------------------------
-- Masteries: each allocated mastery has several effects to choose from; changing one costs no point.
-- Try the others and keep one when the score rises. likedJson: { [first line of the effect] = share of
-- top players who chose it }; as with notables, what players value counts as a bonus, and an effect
-- hardly anybody picks is not tried at all.
-- ---------------------------------------------------------------------------
-- One mastery effect that raises the score by more than an eighth has usually switched a condition on in
-- PoB by itself ("You count as on Low Life..."), which is only true for a build played that way.
-- Such a jump is believed only when a good share of the top players chose that effect.
local function believable(ratio, share)
	return ratio <= 1.12 or share >= 0.3
end

function search.mastery_round(dpsWeight, ehpWeight, likedJson)
	W.dps, W.ehp = dpsWeight or 1, ehpWeight or 1
	local liked = likedJson and dkjson.decode(likedJson) or nil
	local spec = build.spec
	recalc()
	local before = build.calcsTab.mainOutput
	local s0, p0 = score(before), problems(before)
	if s0 <= 0 then return dkjson.encode({ error = "nothing to score" }) end
	local used = {}
	for _, eid in pairs(spec.masterySelections) do used[eid] = true end
	local function set(node, effect)
		node.sd = effect.sd
		node.allMasteryOptions = false
		spec.tree:ProcessStats(node)
		spec.masterySelections[node.id] = effect.id
	end
	local function share(effect) return liked and (liked[effect.sd[1]] or 0) or 0 end
	local best
	for _, node in pairs(spec.allocNodes) do
		-- a mastery turned into a tattoo or runegraft (hashOverrides) is another node now: leave it alone
		local nowId = node.type == "Mastery" and not (spec.hashOverrides and spec.hashOverrides[node.id])
			and not node.isTattoo and spec.masterySelections[node.id]
		local now = nowId and spec.tree.masteryEffects[nowId]
		if now and node.masteryEffects then
			for _, fx in ipairs(node.masteryEffects) do
				local effect = spec.tree.masteryEffects[fx.effect]
				if effect and effect.id ~= nowId and not used[effect.id] and (not liked or share(effect) >= 0.02) then
					set(node, effect)
					recalc()
					local o = build.calcsTab.mainOutput
					search.calcs = (search.calcs or 0) + 1
					local s1 = score(o)
					local felt = s1 * math.exp((search.beta or 0.3) * (share(effect) - share(now)))
					if s1 > s0 * 1.002 and felt > s0 * 1.002 and problems(o) <= p0 and believable(s1 / s0, share(effect))
						and (not best or felt > best.felt) then
						best = { felt = felt, node = node, effect = effect, was = now, s = s1, dps = dpsOf(o), ehp = ehpOf(o) }
					end
					set(node, now)
				end
			end
		end
	end
	if not best then
		recalc()
		return dkjson.encode({ improved = false })
	end
	set(best.node, best.effect)
	local kept = {}
	for _, id in ipairs(spec.allocExtendedNodes or {}) do
		if spec.allocNodes[id] then kept[#kept + 1] = id end
	end
	spec.allocExtendedNodes = kept
	spec:AddUndoState()
	recalc()
	return dkjson.encode({ improved = true, mastery = best.node.dn, was = best.was.sd[1], now = best.effect.sd[1],
		pobPct = (best.s / s0 - 1) * 100, dps = best.dps, ehp = best.ehp })
end

-- ---------------------------------------------------------------------------
-- Rare items: what to search the trade site for. For one slot, with that slot empty, how much the
-- score rises per point of each common modifier. The trade site can sort listings by such a weighted
-- sum, so "the best rare for this build under this price" becomes one search.
-- tests: { { line = "+50 to maximum Life", amount = 50 }, ... }
-- ---------------------------------------------------------------------------
function search.rare_weights(dpsWeight, ehpWeight, slotName, testsJson)
	W.dps, W.ehp = dpsWeight or 1, ehpWeight or 1
	local tests = dkjson.decode(testsJson)
	local slot = build.itemsTab.slots[slotName]
	local cur = slot and build.itemsTab.items[slot.selItemId]
	if not slot then return dkjson.encode({ error = "unknown slot" }) end
	if not cur or not cur.base then return dkjson.encode({ error = "empty" }) end
	-- the same base with nothing on it stands in for "any rare of this kind"
	local function bare(extra)
		local text = "Rarity: RARE\nNew Item\n" .. cur.baseName .. "\n" .. (extra or "")
		return new("Item"):Item(text)
	end
	recalc()
	local calc = build.calcsTab:GetMiscCalculator()
	local empty = calc({ repSlotName = slotName, repItem = bare() }, false)
	local sEmpty = score(empty)
	if sEmpty <= 0 then return dkjson.encode({ error = "nothing to score" }) end
	local out = {}
	for i, t in ipairs(tests) do
		local ok, o = pcall(function() return calc({ repSlotName = slotName, repItem = bare(t.line) }, false) end)
		search.calcs = (search.calcs or 0) + 1
		local gain = ok and o and (score(o) / sEmpty - 1) or 0
		out[i] = gain > 0 and gain / t.amount * 100 or 0   -- % of score per point
	end
	return dkjson.encode({ weights = out, type = cur.type, base = cur.baseName, rarity = cur.rarity, name = cur.title or cur.name,
		links = linksIn(slotName), subType = cur.base.subType })
end



-- A mastery the tree does not have yet. It costs a point, which comes from the least useful single
-- point of the tree; the change is kept only when PoB's score rises.
function search.mastery_add(dpsWeight, ehpWeight, likedJson)
	W.dps, W.ehp = dpsWeight or 1, ehpWeight or 1
	local liked = likedJson and dkjson.decode(likedJson) or nil
	local spec = build.spec
	recalc()
	local before = build.calcsTab.mainOutput
	local s0, p0 = score(before), problems(before)
	if s0 <= 0 then return dkjson.encode({ error = "nothing to score" }) end
	local beta = search.beta or 0.3
	local used = {}
	for _, eid in pairs(spec.masterySelections) do used[eid] = true end
	local function share(effect) return liked and (liked[effect.sd[1]] or 0) or 0 end
	local FIELDS = { "sd", "allMasteryOptions", "modList", "mods", "modKey", "reminderText" }
	local function keep(node) local t = {} for _, k in ipairs(FIELDS) do t[k] = node[k] end return t end
	local function back(node, t) for _, k in ipairs(FIELDS) do node[k] = t[k] end end
	local function set(node, effect)
		node.sd = effect.sd
		node.allMasteryOptions = false
		spec.tree:ProcessStats(node)
	end
	-- 1. what each effect of each mastery within reach would add, if there were a point for it
	local calc = build.calcsTab:GetMiscCalculator()
	local cands = {}
	for _, node in pairs(spec.nodes) do
		if node.type == "Mastery" and not node.alloc and plain(node) and node.path and node.pathDist == 1 and node.masteryEffects
			and not (spec.hashOverrides and spec.hashOverrides[node.id]) then
			local orig = keep(node)
			for _, fx in ipairs(node.masteryEffects) do
				local effect = spec.tree.masteryEffects[fx.effect]
				if effect and not used[effect.id] and (not liked or share(effect) >= 0.05) then
					set(node, effect)
					local ok, o = pcall(function() return calc({ addNodes = { [node] = true } }, false) end)
					search.calcs = (search.calcs or 0) + 1
					if ok and o and score(o) > s0 * 1.002 and problems(o) <= p0 and believable(score(o) / s0, share(effect)) then
						cands[#cands + 1] = { node = node, effect = effect, felt = score(o) * math.exp(beta * share(effect)) }
					end
				end
			end
			back(node, orig)
		end
	end
	if #cands == 0 then
		recalc()
		return dkjson.encode({ improved = false })
	end
	table.sort(cands, function(a, b) return a.felt > b.felt end)
	-- 2. the point: one of the four single points whose loss costs least, tried for real
	local list, best = removable(1), nil
	local function swap(c, r)
		spec:DeallocNode(r.node)
		if not (c.node.path and c.node.pathDist == 1) then return false end   -- the point held the mastery's own notable
		set(c.node, c.effect)
		spec.masterySelections[c.node.id] = c.effect.id
		spec:AllocNode(c.node)
		recalc()
		return true
	end
	for i = 1, math.min(3, #cands) do
		local c = cands[i]
		for k = 1, math.min(4, #list) do
			local r = list[k]
			local saved, usedBefore, orig = snapshot(), spec:CountAllocNodes(), keep(c.node)
			if swap(c, r) then
				local o = build.calcsTab.mainOutput
				local s1 = score(o)
				local felt = s1 * liking(-r.taste) * math.exp(beta * share(c.effect))
				if s1 > s0 * 1.002 and felt > s0 * 1.002 and problems(o) <= p0 and spec:CountAllocNodes() <= usedBefore
					and (not best or felt > best.felt) then
					best = { felt = felt, c = c, r = r, s = s1, dps = dpsOf(o), ehp = ehpOf(o) }
				end
			end
			restore(saved)
			back(c.node, orig)
			recalc()
		end
	end
	if not best then return dkjson.encode({ improved = false }) end
	swap(best.c, best.r)
	local kept = {}
	for _, id in ipairs(spec.allocExtendedNodes or {}) do
		if spec.allocNodes[id] then kept[#kept + 1] = id end
	end
	spec.allocExtendedNodes = kept
	spec:AddUndoState()
	recalc()
	return dkjson.encode({ improved = true, new = true, mastery = best.c.node.dn, now = best.c.effect.sd[1],
		removed = best.r.names, removedNode = best.r.node.dn, pobPct = (best.s / s0 - 1) * 100, dps = best.dps, ehp = best.ehp },
		{ empty_table_as_array = true })
end

-- Every slot that holds an item which is not unique: what a rare (or magic) replacement could be looked for.
-- kind: "gear" (armour, jewellery), "weapon", "offhand" (shield, quiver), "jewel", "flask".
-- For jewels `keep` says how much of the score the jewel carries, so the weakest one can be picked.
function search.rare_slots()
	recalc()
	local tab, out = build.itemsTab, {}
	local calc, base = build.calcsTab:GetMiscCalculator()
	local s0 = score(base)
	local GEAR = { Helmet = true, ["Body Armour"] = true, Gloves = true, Boots = true, Amulet = true,
		["Ring 1"] = true, ["Ring 2"] = true, Belt = true }
	for _, slot in ipairs(tab.orderedSlots) do
		local name = slot.slotName
		local item = tab.items[slot.selItemId]
		if item and item.base and item.rarity ~= "UNIQUE" and item.rarity ~= "RELIC"
			and not name:find("Swap") and not name:find("Abyssal") then
			local row = { slot = name, type = item.type, base = item.baseName, subType = item.base.subType,
				rarity = item.rarity, name = item.title or item.name, links = linksIn(name) }
			if slot.nodeId then
				if build.spec.allocNodes[slot.nodeId] and not item.clusterJewel and item.type == "Jewel" and s0 > 0 then
					row.kind = "jewel"
					local ok, o = pcall(function()
						return calc({ repSlotName = name, repItem = new("Item"):Item("Rarity: RARE\nNew Item\n" .. item.baseName .. "\n") }, false)
					end)
					row.keep = ok and o and score(o) > 0 and s0 / score(o) or 1
				end
			elseif name:find("^Flask") then
				local set = tab.activeItemSet and tab.activeItemSet[name]
				if item.base.flask and item.base.flask.buff and (slot.active or (set and set.active)) then row.kind = "flask" end
			elseif name == "Weapon 1" or name == "Weapon 2" then
				local w = item.weaponData and item.weaponData[1]
				if item.base.weapon and w then
					row.kind = "weapon"
					row.pdps, row.edps, row.dps = w.PhysicalDPS or 0, w.ElementalDPS or 0, w.TotalDPS or 0
				else
					row.kind = "offhand"
				end
			elseif GEAR[name] then
				row.kind = "gear"
			end
			if row.kind then out[#out + 1] = row end
		end
	end
	return dkjson.encode({ slots = out }, { empty_table_as_array = true })
end


-- The five flasks as they are: kind (base name; a unique by its own name) and the modifier lines of the others.
-- Life and mana flasks do nothing to PoB's numbers, so they are compared with what the top players carry
-- (추천/recommend.py flask_advice) instead of being calculated.
function search.flasks()
	local out = {}
	for i = 1, 5 do
		local slot = build.itemsTab.slots["Flask " .. i]
		local item = slot and build.itemsTab.items[slot.selItemId]
		if item and item.base then
			local unique = item.rarity == "UNIQUE" or item.rarity == "RELIC"
			local row = { slot = "Flask " .. i, kind = unique and (item.title or item.name) or item.baseName, unique = unique or nil, lines = {} }
			if not unique then
				for _, list in ipairs({ item.implicitModLines or {}, item.explicitModLines or {} }) do
					for _, m in ipairs(list) do
						if m.line and not m.line:find("^Used ") and not m.line:find("^Reused ") then row.lines[#row.lines + 1] = m.line end
					end
				end
			end
			out[#out + 1] = row
		end
	end
	return dkjson.encode({ flasks = out }, { empty_table_as_array = true })
end


-- Cluster jewels. A cluster jewel is its notables: for every rare cluster jewel in an allocated socket, each notable
-- is swapped for every other notable that kind of jewel can roll, the jewel is worn and PoB calculates.
-- Returns, per jewel, the best swap; the trade site is then asked for a jewel with those notables.
local function clusterNotables(tag)
	local out, seen = {}, {}
	for _, mod in pairs(build.data.itemMods.JewelCluster or {}) do
		local name = mod[1] and mod[1]:match("^1 Added Passive Skill is (.+)$")
		if name and not seen[name] and mod.weightKey then
			for i, key in ipairs(mod.weightKey) do
				if key == tag and (mod.weightVal[i] or 0) > 0 then seen[name] = true out[#out + 1] = name break end
			end
		end
	end
	table.sort(out)
	return out
end

function search.cluster_options(dpsWeight, ehpWeight, most)
	W.dps, W.ehp = dpsWeight or 1, ehpWeight or 1
	recalc()
	local tab, spec = build.itemsTab, build.spec
	local base = build.calcsTab.mainOutput
	local s0, p0, n0 = score(base), problems(base), spec:CountAllocNodes()
	if s0 <= 0 then return dkjson.encode({ error = "nothing to score" }) end
	local b = { dps = dpsOf(base), ehp = ehpOf(base) }
	-- wearing another cluster jewel rebuilds its part of the tree and PoB drops what was allocated behind it
	-- (a jewel in its socket, the nodes of that jewel): the allocation is put back after every change
	local saved = snapshot()
	local jewels = {}
	for _, slot in ipairs(tab.orderedSlots) do
		local item = tab.items[slot.selItemId]
		if slot.nodeId and item and item.clusterJewel and item.rarity ~= "UNIQUE" and item.rarity ~= "RELIC" and spec.allocNodes[slot.nodeId] then
			jewels[#jewels + 1] = { slot = slot, item = item }
		end
	end
	-- the larger the jewel, the more it carries: large ones first, and no more than `most` of them
	table.sort(jewels, function(x, y) return (x.item.clusterJewel.sizeIndex or 0) > (y.item.clusterJewel.sizeIndex or 0) end)
	local out = {}
	for k = 1, math.min(most or 3, #jewels) do
		local slot, item = jewels[k].slot, jewels[k].item
		local raw = item:BuildRaw()
		local lines, have = {}, {}
		for line in (raw .. "\n"):gmatch("(.-)\n") do
			lines[#lines + 1] = line
			local name = line:match("1 Added Passive Skill is (.+)$")
			if name and not name:find("Jewel Socket") then have[name] = #lines end
		end
		local skill = item.clusterJewelSkill
		local row = { slot = slot.slotName, name = item.title or item.name, base = item.baseName, skill = skill,
			nodes = item.clusterJewelNodeCount, notables = {}, raw = raw,
			enchant = item.clusterJewel.skills[skill] and item.clusterJewel.skills[skill].enchant or {} }
		for name in pairs(have) do row.notables[#row.notables + 1] = name end
		table.sort(row.notables)
		local best
		for _, cand in ipairs(clusterNotables(skill)) do
			if not have[cand] then
				for old, at in pairs(have) do
					local written = lines[at]
					lines[at] = written:gsub("1 Added Passive Skill is .+$", "1 Added Passive Skill is " .. cand)
					local ok, made = pcall(function() return new("Item"):Item(table.concat(lines, "\n")) end)
					lines[at] = written
					if ok and made and made.base then
						local off = putOn(slot.slotName, made)
						restore(saved)
						recalc()
						local o = build.calcsTab.mainOutput
						search.calcs = (search.calcs or 0) + 1
						local s1 = score(o)
						if s1 > s0 * 1.01 and problems(o) <= p0 and spec:CountAllocNodes() <= n0 and (not best or s1 > best.s) then
							best = { s = s1, was = old, now = cand, pobPct = (s1 / s0 - 1) * 100, dps = dpsOf(o), ehp = ehpOf(o),
								dpsPct = (dpsOf(o) / math.max(b.dps, 1) - 1) * 100, ehpPct = (ehpOf(o) / math.max(b.ehp, 1) - 1) * 100 }
						end
						off()
						restore(saved)
					end
				end
			end
		end
		recalc()
		if best then best.s = nil row.best = best end
		out[#out + 1] = row
	end
	recalc()
	return dkjson.encode({ jewels = out, total = #jewels }, { empty_table_as_array = true })
end
