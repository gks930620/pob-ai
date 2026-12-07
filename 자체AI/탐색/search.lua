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
	local d = (m and (m.CombinedDPS or m.TotalDPS)) or o.CombinedDPS or o.TotalDPS or 0
	if d ~= d or d == math.huge then return 0 end
	return d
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

-- Imported characters arrive with whichever gem group came first as "main". Use the one that deals the damage.
function search.pick_main()
	local best, bestDps = build.mainSocketGroup, -1
	for i, g in ipairs(build.skillsTab.socketGroupList) do
		if g.enabled then
			build.mainSocketGroup = i
			recalc()
			local d = dpsOf(build.calcsTab.mainOutput)
			if d > bestDps then best, bestDps = i, d end
		end
	end
	build.mainSocketGroup = best
	recalc()
	local skill = build.calcsTab.mainEnv and build.calcsTab.mainEnv.player.mainSkill
	return dkjson.encode({ group = best, skill = skill and skill.activeEffect.grantedEffect.name or nil })
end

function search.state()
	local o = build.calcsTab.mainOutput
	local used = build.spec:CountAllocNodes()
	return dkjson.encode({ dps = dpsOf(o), ehp = ehpOf(o), life = o.Life or 0, es = o.EnergyShield or 0,
		score = score(o), problems = problems(o), points = used })
end

-- Every group of points that can be taken out together without cutting anything else off.
local function removable(maxPoints)
	local calc, base = build.calcsTab:GetMiscCalculator()
	local s0, list = score(base), {}
	for _, node in pairs(build.spec.allocNodes) do
		if plain(node) and node.depends and #node.depends <= maxPoints then
			local set, points, ok, names = {}, 0, true, {}
			for _, d in ipairs(node.depends) do
				-- keystones define the build; they are neither removed nor added
				if not plain(d) or d.type == "Keystone" then ok = false break end
				set[d] = true
				if d.type ~= "Mastery" then points = points + 1 end
				if d.type == "Notable" or d.type == "Keystone" then names[#names + 1] = d.dn end
			end
			if ok and points > 0 then
				local o = calc({ removeNodes = set }, false)
				local loss = s0 - score(o)
				-- A notable whose removal changes nothing is one the calculator cannot see (leech, extra
				-- projectiles, utility). A top player took it for a reason, so it is not free to remove.
				if not (#names > 0 and math.abs(loss) < s0 * 1e-6) then
					list[#list + 1] = { node = node, points = points, loss = loss / points, names = names }
				end
			end
		end
	end
	table.sort(list, function(a, b) return a.loss < b.loss end)
	return list
end

-- Spend up to `points` on whatever raises the score most per point, one pick at a time.
local function spend(points, skip)
	local picked = {}
	while points > 0 do
		local calc, base = build.calcsTab:GetMiscCalculator()
		local s0, p0 = score(base), problems(base)
		local best, bestGain
		for _, node in pairs(build.spec.nodes) do
			if not node.alloc and plain(node) and node.type ~= "Mastery" and node.path and node.pathDist
				and node.pathDist <= points and not skip[node.id]
				and (node.type == "Notable" or (node.type == "Normal" and node.pathDist == 1)) then
				local add = {}
				for _, p in ipairs(node.path) do add[p] = true end
				local o = calc({ addNodes = add }, false)
				local gain = (score(o) - s0) / node.pathDist
				if problems(o) <= p0 and gain > 0 and (not bestGain or gain > bestGain) then best, bestGain = node, gain end
			end
		end
		if not best then break end
		points = points - best.pathDist
		picked[#picked + 1] = best.dn
		build.spec:AllocNode(best)
		recalc()
	end
	return picked
end

-- One round: take out the least useful points, spend them again, keep the result only if the score rose.
function search.round(dpsWeight, ehpWeight, maxPoints, tries)
	W.dps, W.ehp = dpsWeight or 1, ehpWeight or 1
	maxPoints, tries = maxPoints or 5, tries or 6
	recalc()
	local before = build.calcsTab.mainOutput
	local s0, p0 = score(before), problems(before)
	if s0 <= 0 then return dkjson.encode({ error = "nothing to score" }) end
	local list, tried = removable(maxPoints), 0
	for i = 1, math.min(tries, #list) do
		local cand = list[i]
		tried = tried + 1
		local saved = build.spec:CreateUndoState()
		local skip = {}
		for _, d in ipairs(cand.node.depends) do skip[d.id] = true end
		build.spec:DeallocNode(cand.node)
		recalc()
		local picked = spend(cand.points, skip)
		local after = build.calcsTab.mainOutput
		local s1 = score(after)
		if s1 > s0 * 1.001 and problems(after) <= p0 and #picked > 0 then
			build.spec:AddUndoState()
			return dkjson.encode({ improved = true, removed = cand.names, points = cand.points, added = picked,
				gainPct = (s1 / s0 - 1) * 100, dps = dpsOf(after), ehp = ehpOf(after), tried = tried })
		end
		build.spec:RestoreUndoState(saved)
		recalc()
	end
	return dkjson.encode({ improved = false, tried = tried })
end
