local M = {}

M.SNOWBLOCKER_TAGS = { "snowblocker", "fire", "HASHEATER" }
M.SNOWBLOCKER_NOT_TAGS = { "INLIMBO", "blueflame", "fx" }
M.SNOWBLOCKER_DIST = 10
M.BATCH_MAX_WAVES = 100

M.GRID_PRESETS = {
	default = { rows = 40, lines = 40 },
	medium = { rows = 28, lines = 28 },
	light = { rows = 24, lines = 24 },
}

local function GetWaveKey(x, z, spacing_x, spacing_y)
	local gx = math.floor(x / spacing_x + 0.5)
	local gz = math.floor(z / spacing_y + 0.5)
	return gx * 100000 + gz
end
M.GetWaveKey = GetWaveKey

local function GetForgiveness(G)
	local tuning = G.rawget(G, "TUNING")
	local forg = type(tuning) == "table" and tuning.POLAR_SNOW_FORGIVENESS or nil
	return type(forg) == "table" and forg.SNOWWAVE or -1
end

local function QueryBlockerCache(G, cx, cz, half_x, half_z, range_mod)
	local sim = G.rawget(G, "TheSim")
	if sim == nil or type(sim.FindEntities) ~= "function" then
		return nil
	end
	local half_diag = math.sqrt(half_x * half_x + half_z * half_z)
	local query_r = half_diag + M.SNOWBLOCKER_DIST + 1
	local ents = sim:FindEntities(cx, 0, cz, query_r, nil, M.SNOWBLOCKER_NOT_TAGS, M.SNOWBLOCKER_TAGS)
	local blockers = {}
	local max_d = M.SNOWBLOCKER_DIST
	for i = 1, #ents do
		local v = ents[i]
		if v ~= nil and v._snowblockrange ~= nil and type(v._snowblockrange.value) == "function" then
			local base = v._snowblockrange:value() or 0
			if base > 0 then
				local range = base + range_mod
				if range > 0 then
					local eff = range > max_d and max_d or range
					local vx, vy, vz
					if v.Transform ~= nil and type(v.Transform.GetWorldPosition) == "function" then
						vx, vy, vz = v.Transform:GetWorldPosition()
					else
						vx, vy, vz = v.x, v.y, v.z
					end
					if vx ~= nil and vz ~= nil then
						vy = vy or 0
						blockers[#blockers + 1] = {
							x = vx,
							y = vy,
							z = vz,
							r2 = eff * eff,
						}
					end
				end
			end
		end
	end
	return blockers
end
M.QueryBlockerCache = QueryBlockerCache

local function IsBlockedByCache(G, blockers, x, z)
	local rm = G.rawget(G, "RoadManager")
	if rm ~= nil and type(rm.IsOnRoad) == "function" and rm:IsOnRoad(x, 0, z) then
		return true
	end
	if blockers == nil then
		return false
	end
	for i = 1, #blockers do
		local b = blockers[i]
		local dx = b.x - x
		local dz = b.z - z
		local dsq = dx * dx + b.y * b.y + dz * dz
		if dsq <= b.r2 then
			return true
		end
	end
	return false
end
M.IsBlockedByCache = IsBlockedByCache

local function PruneWaves(waves_positions, min_x, max_x, min_z, max_z, is_in_snow)
	local eps = 0.01
	local removed = 0
	for key, wave in pairs(waves_positions) do
		if wave == nil or not wave:IsValid() then
			waves_positions[key] = nil
			removed = removed + 1
		elseif wave.Transform ~= nil and type(wave.Transform.GetWorldPosition) == "function" then
			local wx, _, wz = wave.Transform:GetWorldPosition()
			local outside = wx < min_x - eps or wx > max_x + eps or wz < min_z - eps or wz > max_z + eps
			if outside then
				removed = removed + 1
			end
			if outside or (is_in_snow ~= nil and not is_in_snow(wx, wz)) then
				wave:DoWaveFade(true, wave.Remove)
				waves_positions[key] = nil
			end
		end
	end
	return removed
end

function M.Install(G, self, opts, log)
	if type(self) ~= "table" or self.inst == nil then
		return "inert: invalid snowwaver component"
	end
	if G.rawget(self, "_wlsnowopt_installed") then
		return "inert: already installed"
	end
	if type(self.GetWavePosition) ~= "function" or type(self.SetWaves) ~= "function"
		or type(self.OnUpdate) ~= "function" or type(self.RemoveWaves) ~= "function" then
		return "inert: snowwaver API changed"
	end

	local preset_name = type(opts) == "table" and opts.grid_preset or "default"
	local preset = M.GRID_PRESETS[preset_name] or M.GRID_PRESETS.default
	local update_rate_override = type(opts) == "table" and tonumber(opts.update_rate) or 0

	self.rows = preset.rows
	self.lines = preset.lines

	local inst = self.inst
	local orig_remove = self.RemoveWaves
	local orig_enable = self.Enable

	local batch_index = 1
	local batch_total = 0
	local batch_max = M.BATCH_MAX_WAVES

	self._wlsnowopt_installed = true
	self._wlsnowopt_stats = {
		cache_queries = 0,
		passes_started = 0,
		oob_pruned = 0,
	}

	function self:RemoveWaves()
		batch_index = 1
		batch_total = 0
		return orig_remove(self)
	end

	if update_rate_override ~= nil and update_rate_override > 0 and type(orig_enable) == "function" then
		function self:Enable(enabled)
			local res = orig_enable(self, enabled)
			if self:IsEnabled() and self.update_internal ~= nil then
				self.update_internal:Cancel()
				self.update_internal = inst:DoPeriodicTask(update_rate_override, function()
					self.blocker_update = true
				end)
			end
			return res
		end
	end

	function self:SetWaves()
		local world = G.rawget(G, "TheWorld")
		local cam = G.rawget(G, "TheCamera")
		local wt = G.rawget(G, "WORLD_TILES")
		if world == nil or world.Map == nil or cam == nil or cam.currentpos == nil or wt == nil then
			return
		end
		local polar_snow_tile = wt.POLAR_SNOW
		if polar_snow_tile == nil then
			return
		end

		local cx, cy, cz = world.Map:GetTileCenterPoint(cam.currentpos:Get())
		local tile_x, tile_y = world.Map:GetTileCoordsAtPoint(cx, cy, cz)
		local tile_changed = (tile_x ~= self.last_tile[1] or tile_y ~= self.last_tile[2])

		local half_x = ((self.lines - 1) * self.spacing_x) / 2
		local half_z = ((self.rows - 1) * self.spacing_y) / 2

		if self.blocker_update or tile_changed then
			if tile_changed and self.last_tile[1] ~= nil then
				local pruned = PruneWaves(self.waves_positions, cx - half_x, cx + half_x, cz - half_z, cz + half_z)
				self._wlsnowopt_stats.oob_pruned = self._wlsnowopt_stats.oob_pruned + pruned
			end
			self._wlsnowopt_stats.passes_started = self._wlsnowopt_stats.passes_started + 1
			batch_index = 1
			batch_total = self.rows * self.lines
			self.last_tile = { tile_x, tile_y }
			self.blocker_update = nil
		end
		if batch_index > batch_total then
			return
		end

		local map = world.Map
		local spacing_x = self.spacing_x
		local spacing_y = self.spacing_y
		local lines = self.lines
		local waves_positions = self.waves_positions
		local spawn = G.rawget(G, "SpawnPrefab")
		local forgiveness = GetForgiveness(G)
		-- Replication can move, add or remove blockers without raising snowwave_blockerupdate.
		-- A single spatial query is shared by this batch and its final validation, never across frames.
		local blocker_cache = QueryBlockerCache(G, cx, cz, half_x, half_z, forgiveness)
		if blocker_cache ~= nil then
			self._wlsnowopt_stats.cache_queries = self._wlsnowopt_stats.cache_queries + 1
		end

		local function IsInSnow(x, z)
			return map:GetTileAtPoint(x, 0, z) == polar_snow_tile
				and not IsBlockedByCache(G, blocker_cache, x, z)
		end

		local processed = 0
		while processed < batch_max and batch_index <= batch_total do
			local row = math.floor((batch_index - 1) / lines) + 1
			local line = (batch_index - 1) % lines + 1
			local pt = self:GetWavePosition(row, line, cx, cy, cz)
			local pt_key = GetWaveKey(pt.x, pt.z, spacing_x, spacing_y)
			local wave = waves_positions[pt_key]
			if wave ~= nil and not wave:IsValid() then
				waves_positions[pt_key] = nil
				wave = nil
			end

			local insnow = IsInSnow(pt.x, pt.z)

			if wave == nil and insnow then
				if type(spawn) == "function" then
					wave = spawn("snowwave")
					if wave ~= nil then
						wave.Transform:SetPosition(pt.x, pt.y, pt.z)
						waves_positions[pt_key] = wave
						wave:DoWaveFade()
					end
				end
			elseif wave ~= nil then
				if not insnow and not wave._fading then
					wave:DoWaveFade(true)
				elseif insnow and wave._fading then
					wave:DoWaveFade()
				end
			end

			batch_index = batch_index + 1
			processed = processed + 1
		end

		if batch_index > batch_total then
			-- A blocker may now cover waves processed by earlier batches. Like upstream,
			-- recheck live waves here before removing them and let later passes refill empty cells.
			local pruned = PruneWaves(waves_positions, cx - half_x, cx + half_x, cz - half_z, cz + half_z, IsInSnow)
			self._wlsnowopt_stats.oob_pruned = self._wlsnowopt_stats.oob_pruned + pruned
		end
	end

	function self:OnUpdate(dt)
		if not self:IsEnabled() then
			self:RemoveWaves()
			inst:StopUpdatingComponent(self)
			return
		end

		local tile_changed = false
		local world = G.rawget(G, "TheWorld")
		local cam = G.rawget(G, "TheCamera")
		if world ~= nil and world.Map ~= nil and cam ~= nil and cam.currentpos ~= nil and self.last_tile[1] ~= nil then
			local cx, cy, cz = world.Map:GetTileCenterPoint(cam.currentpos:Get())
			local tx, ty = world.Map:GetTileCoordsAtPoint(cx, cy, cz)
			tile_changed = (tx ~= self.last_tile[1] or ty ~= self.last_tile[2])
		end

		if self.blocker_update or tile_changed or batch_index <= batch_total then
			self:SetWaves()
		end
	end

	if log ~= nil then
		log(string.format("installed on snowwaver (grid=%dx%d, update_rate=%s)",
			self.rows, self.lines, update_rate_override > 0 and (tostring(update_rate_override) .. "s") or "default"))
	end
	return "installed"
end

return M
