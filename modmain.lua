local G = GLOBAL
local TAG = "[WinterlandsSnowOpt]"

local function Log(msg)
	print(TAG .. " " .. tostring(msg))
end

local chunk = G.kleiloadlua(MODROOT .. "runtime/snowwaver_opt.lua")
local ok, opt = false, chunk
if type(chunk) == "function" then
	ok, opt = G.pcall(chunk)
end

if not ok or type(opt) ~= "table" or type(opt.Install) ~= "function" then
	Log("module failed to load, leaving snowwaver untouched: " .. tostring(opt))
	return
end

local OPTS = {
	grid_preset = GetModConfigData("grid_preset") or "default",
	update_rate = GetModConfigData("update_rate") or 0,
}

AddComponentPostInit("snowwaver", function(self)
	local ok_i, res = G.pcall(opt.Install, G, self, OPTS, Log)
	if not ok_i then
		Log("install failed, leaving Winterlands snowwaver untouched: " .. tostring(res))
	elseif res ~= "installed" then
		Log(tostring(res))
	end
end)
