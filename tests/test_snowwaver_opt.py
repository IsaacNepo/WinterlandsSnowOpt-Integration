"""Offline regression tests using DST and The Winterlands Lua from local installations."""
import base64
import os
import re
import struct
import unittest
from pathlib import Path
from zipfile import ZipFile

from lupa.lua51 import LuaRuntime

ROOT = Path(__file__).resolve().parents[1]
DST_SCRIPTS_ZIP = Path(os.environ["DST_SCRIPTS_ZIP"])
WL_ROOT = Path(os.environ["WINTERLANDS_MOD_DIR"])
SCRIPTS = ZipFile(DST_SCRIPTS_ZIP)
snapshot = os.environ.get("WINTERLANDS_TEST_SNAPSHOT")
TEST_SNAPSHOT = Path(snapshot) if snapshot else None


def read_text(path):
    return Path(path).read_text(encoding="utf-8", errors="replace")


def game(path):
    return SCRIPTS.read("scripts/" + path).decode("utf-8", "replace")


def load_snapshot_tiles():
    if TEST_SNAPSHOT is None:
        return None
    s = TEST_SNAPSHOT.read_text(encoding="utf-8", errors="replace")
    w = int(re.search(r"width=(\d+)", s).group(1))
    h = int(re.search(r"height=(\d+)", s).group(1))
    raw = base64.b64decode(re.search(r'tiles="([^"]+)"', s).group(1))
    tiles = struct.unpack("<" + "H" * ((len(raw) - 9) // 2), raw[9:])
    return w, h, tiles


def build_snowwaver_sim(
    optimize=True,
    opt_src=None,
    opts=None,
    center=(0.0, 0.0),
    blockers=None,
    road_fn=None,
    map_info=None,
):
    lua = LuaRuntime(unpack_returned_tuples=True)
    lua.execute(game("class.lua"))

    if map_info is not None:
        w, h, tiles = map_info

        def py_get_tile(wx, wz):
            tx = int(wx // 4 + w // 2)
            tz = int(wz // 4 + h // 2)
            if 0 <= tx < w and 0 <= tz < h:
                return tiles[tz * w + tx]
            return 1

        lua.globals()._py_get_tile = py_get_tile
    else:
        lua.globals()._py_get_tile = lambda wx, wz: 287  # 100% POLAR_SNOW

    lua.globals()._sw_src = read_text(WL_ROOT / "scripts" / "components" / "snowwaver.lua")
    lua.globals()._map_src = read_text(WL_ROOT / "postinit" / "components" / "map.lua")
    lua.globals()._py_is_road = road_fn if road_fn is not None else (lambda x, z: False)

    if blockers is None:
        blockers = [
            (center[0] + 4.0, 0.0, center[1] + 4.0, 5),
            (center[0] - 10.0, 0.0, center[1] + 6.0, 6),
            (center[0] + 14.0, 0.0, center[1] - 8.0, 4),
            # Edge/corner blocker near (+39, +39) to stress query radius
            (center[0] + 42.0, 0.0, center[1] + 40.0, 6),
            # Large range (> SNOWBLOCKER_DIST=10) to verify exact 10u cap parity
            (center[0] - 26.0, 0.0, center[1] - 24.0, 14),
            # Elevated blocker (y=2) to verify 3D GetDistanceSqToPoint parity
            (center[0] + 20.0, 2.0, center[1] + 22.0, 5),
        ]

    blockers_lua = ", ".join(
        f"{{ x = {bx}, y = {by}, z = {bz}, range = {br} }}" for bx, by, bz, br in blockers
    )

    lua.execute(f"""
        GLOBAL = _G
        TILE_SCALE = 4
        WORLD_TILES = {{ POLAR_SNOW = 287, POLAR_ICE = 286 }}
        TUNING = {{
            POLAR_WAVES_ENABLED = true,
            SNOWWAVER_UPDATE_RATE = 1,
            POLAR_SNOW_FORGIVENESS = {{ SNOWWAVE = -1, PLOWING = -1 }},
        }}
        function IsTableEmpty(t) return next(t) == nil end
        function Vector3(x, y, z)
            return {{ x=x, y=y, z=z, Get=function(s) return s.x, s.y, s.z end }}
        end
        RoadManager = {{ IsOnRoad = function(_, x, y, z) return _py_is_road(x, z) end }}

        function NewBlocker(b)
            b._snowblockrange = {{ value = function() return b.range end }}
            b.Transform = {{ GetWorldPosition = function() return b.x, b.y, b.z end }}
            b.GetDistanceSqToPoint = function(s, x, y, z)
                local dx, dy, dz = s.x - x, (s.y or 0) - (y or 0), s.z - z
                return dx*dx + dy*dy + dz*dz
            end
            return b
        end
        _BLOCKERS = {{ {blockers_lua} }}
        for _, b in ipairs(_BLOCKERS) do NewBlocker(b) end

        _FIND_COUNT = 0
        TheSim = {{
            FindEntities = function(self, x, y, z, r)
                _FIND_COUNT = _FIND_COUNT + 1
                local out = {{}}
                local r2 = r * r
                for _, b in ipairs(_BLOCKERS) do
                    local dx, dy, dz = b.x - x, (b.y or 0) - (y or 0), b.z - z
                    if dx*dx + dy*dy + dz*dz <= r2 then
                        out[#out + 1] = b
                    end
                end
                return out
            end
        }}

        Map = {{
            GetTileAtPoint = function(self, x, y, z) return _py_get_tile(x, z) end,
            GetTileCenterPoint = function(self, x, y, z)
                return (math.floor(x / 4) + 0.5) * 4, 0, (math.floor(z / 4) + 0.5) * 4
            end,
            GetTileCoordsAtPoint = function(self, x, y, z)
                return math.floor(x / 4), math.floor(z / 4)
            end,
            IsOceanIceAtPoint = function() return false end,
        }}
        package.preload["components/map"] = function() return Map end
        local map_env = setmetatable({{ env = {{}} }}, {{ __index = _G }})
        local fm = assert(loadstring(_map_src, "@map.lua"))
        setfenv(fm, map_env)()

        _LIVE_WAVES = 0
        SpawnPrefab = function(name)
            _LIVE_WAVES = _LIVE_WAVES + 1
            local w = {{
                prefab = name, _valid = true, _fading = false, x = 0, y = 0, z = 0,
            }}
            w.IsValid = function(s) return s._valid end
            w.Remove = function(s)
                if s._valid then s._valid = false; _LIVE_WAVES = _LIVE_WAVES - 1 end
            end
            w.Transform = {{
                SetPosition = function(_, x, y, z) w.x, w.y, w.z = x, y, z end,
                GetWorldPosition = function() return w.x, w.y, w.z end,
            }}
            w.DoWaveFade = function(s, out, cb)
                s._fading = out and true or false
                if cb then cb(s) end
            end
            return w
        end

        _LAST_TASK_PERIOD = nil
        TheCamera = {{ currentpos = Vector3({center[0]}, 0, {center[1]}) }}
        TheWorld = {{
            Map = Map,
            StartUpdatingComponent = function() end,
            StopUpdatingComponent = function() end,
            DoPeriodicTask = function(_, period, fn)
                _LAST_TASK_PERIOD = period
                return {{ Cancel = function() end, fn = fn, period = period }}
            end,
            ListenForEvent = function() end,
            RemoveEventCallback = function() end,
        }}

        local SnowWaver = assert(loadstring(_sw_src, "@snowwaver.lua"))()
        SW = SnowWaver(TheWorld)
    """)

    install_res = None
    if optimize:
        src = opt_src if opt_src is not None else read_text(ROOT / "runtime" / "snowwaver_opt.lua")
        opt_mod = lua.execute(src)
        lua_opts = lua.table_from(opts or {})
        lua.globals().LOGS = lua.table()
        install_res = opt_mod.Install(
            lua.globals(),
            lua.globals().SW,
            lua_opts,
            lua.eval("function(s) LOGS[#LOGS + 1] = s end"),
        )
        lua.globals()._OPT_MOD = opt_mod

    lua.execute("SW:Enable(true)")
    return lua, install_res


class EngineLoadOrderAndModinfoTest(unittest.TestCase):
    def test_all_lua_compile_in_lua51(self):
        lua = LuaRuntime()
        for p in ROOT.rglob("*.lua"):
            lua.compile(p.read_text(encoding="utf-8"))

    def test_modinfo_flags_and_bilingual(self):
        for loc in (None, "en", "zh", "zht", "zhr"):
            lua = LuaRuntime(unpack_returned_tuples=True)
            if loc is not None:
                lua.globals().locale = loc
            lua.execute(read_text(ROOT / "modinfo.lua"))
            g = lua.globals()
            self.assertEqual(g.version, "0.1.1")
            self.assertEqual(g.api_version, 10)
            self.assertTrue(g.dst_compatible)
            self.assertTrue(g.client_only_mod)
            self.assertFalse(g.all_clients_require_mod)
            self.assertEqual(g.priority, -200)
            opts = {o.name: o for o in g.configuration_options.values()}
            self.assertEqual(opts["grid_preset"].default, "default")
            self.assertEqual(opts["update_rate"].default, 0)
            if loc in ("zh", "zht", "zhr"):
                self.assertRegex(g.name, r"[\u4e00-\u9fff]")
                self.assertRegex(opts["grid_preset"].label, r"[\u4e00-\u9fff]")
            else:
                self.assertNotRegex(g.name, r"[\u4e00-\u9fff]")

    def test_real_mods_lua_priority_sort_and_component_postinit(self):
        """Proves via REAL scripts/mods.lua modPrioritySort & GetPostInitFns that client_only_mod (-200)
        loads AFTER The Winterlands (0) and its AddComponentPostInit('snowwaver') executes on client."""
        mods_src = game("mods.lua")
        # Extract exact sanitizepriority + modPrioritySort from real scripts/mods.lua
        s = mods_src.index("    local function sanitizepriority")
        e = mods_src.index("\ttable.sort(self.mods, modPrioritySort)", s)
        sort_block = mods_src[s:e]

        lua = LuaRuntime(unpack_returned_tuples=True)
        lua.execute("function stringidsorter(a, b) return tostring(a) < tostring(b) end")
        lua.execute(sort_block + "\nMOD_SORT = modPrioritySort\n")

        # Load real modinfo.lua of both mods
        wl_info = LuaRuntime()
        wl_info.execute(read_text(WL_ROOT / "modinfo.lua"))
        opt_info = LuaRuntime()
        opt_info.execute(read_text(ROOT / "modinfo.lua"))

        lua.globals().WL_PRIO = wl_info.globals().priority  # nil -> 0
        lua.globals().WL_NAME = wl_info.globals().name
        lua.globals().OPT_PRIO = opt_info.globals().priority  # -200
        lua.globals().OPT_NAME = opt_info.globals().name
        lua.globals().OPT_CLIENT_ONLY = opt_info.globals().client_only_mod
        lua.globals().WL_ALL_CLIENTS = wl_info.globals().all_clients_require_mod

        order = lua.eval("""
            (function()
                local mods = {
                    { modname = "WinterlandsSnowOpt", modinfo = { priority = OPT_PRIO, name = OPT_NAME, client_only_mod = OPT_CLIENT_ONLY } },
                    { modname = "workshop-3383047161", modinfo = { priority = WL_PRIO, name = WL_NAME, all_clients_require_mod = WL_ALL_CLIENTS } },
                }
                table.sort(mods, MOD_SORT)
                return mods[1].modname, mods[2].modname
            end)()
        """)
        self.assertEqual(order, ("workshop-3383047161", "WinterlandsSnowOpt"))

        # Confirm scripts/mods.lua includes client_only_mod in LoadMods / enabledmods / GetPostInitFns
        self.assertIn("table.insert(self.enabledmods, mod.modname)", mods_src)
        self.assertIn("for i,modname in ipairs(self.enabledmods) do", mods_src)
        # Confirm modmain.lua loads cleanly inside DST mod env and hooks snowwaver
        env_lua2 = LuaRuntime(unpack_returned_tuples=True)
        res_hook = env_lua2.eval(r"""
            function(modroot)
                local hooked = {}
                GLOBAL = _G
                function kleiloadlua(path) return loadfile(path) end
                local env = {
                    GLOBAL = _G,
                    MODROOT = modroot,
                    print = function() end,
                    type = type, tostring = tostring, pairs = pairs, ipairs = ipairs,
                    GetModConfigData = function(k) return k == "grid_preset" and "default" or 0 end,
                    AddComponentPostInit = function(name, fn) hooked[name] = fn end,
                }
                local f = assert(loadfile(modroot .. "modmain.lua"))
                setfenv(f, env)
                f()
                return type(hooked["snowwaver"])
            end
        """)(str(ROOT).replace("\\", "/") + "/")
        self.assertEqual(res_hook, "function")


class SnowwaverEquivalenceAndPerfTest(unittest.TestCase):
    def assert_same_waves(self, ref, opt):
        snapshot = """(function()
            local waves = {}
            for key, wave in pairs(SW.waves_positions) do
                if wave:IsValid() then waves[key] = wave._fading end
            end
            return waves
        end)()"""
        ref_waves, opt_waves = dict(ref.eval(snapshot)), dict(opt.eval(snapshot))
        changed = sum(ref_waves.get(key) != opt_waves.get(key) for key in ref_waves.keys() | opt_waves.keys())
        self.assertEqual(changed, 0, "Wave cells or fade states differ from upstream")

    def test_blocker_enters_after_its_cells_were_processed(self):
        ref, _ = build_snowwaver_sim(optimize=False, blockers=[])
        opt, _ = build_snowwaver_sim(blockers=[])
        for lua in (ref, opt):
            lua.execute("""
                function Map:GetTileAtPoint(x, y, z)
                    return (x - 2)^2 + (z + 32)^2 <= 25 and WORLD_TILES.POLAR_SNOW or 1
                end
                SW:SpawnWaves()
                for i = 1, 3 do SW:OnUpdate(1/30) end
            """)
            self.assertEqual(lua.eval("_LIVE_WAVES"), 16)
            lua.execute("""
                _BLOCKERS[1] = NewBlocker({ x = 2, y = 0, z = -32, range = 6 })
                assert(not SW.blocker_update)
                for i = 1, 12 do SW:OnUpdate(1/30) end
            """)
        self.assertEqual(ref.eval("_LIVE_WAVES"), 0)
        self.assertEqual(opt.eval("_LIVE_WAVES"), 0)

    def test_blocker_moves_or_leaves_between_batches(self):
        for change, expected in (("_BLOCKERS[1].z = -32", 1584), ("_BLOCKERS = {}", 1600),
                                 ("_BLOCKERS[1].range = 0", 1600)):
            with self.subTest(change=change):
                ref, _ = build_snowwaver_sim(optimize=False, blockers=[(2, 0, 30, 6)])
                opt, _ = build_snowwaver_sim(blockers=[(2, 0, 30, 6)])
                for _ in range(3):
                    for lua in (ref, opt):
                        lua.execute("SW:OnUpdate(1/30)")
                for lua in (ref, opt):
                    lua.execute("assert(not SW.blocker_update); " + change)
                for _ in range(12):
                    for lua in (ref, opt):
                        lua.execute("SW:OnUpdate(1/30)")
                    self.assert_same_waves(ref, opt)
                self.assertEqual(ref.eval("_LIVE_WAVES"), expected)

    def test_existing_waves_keep_upstream_fade_when_blocker_leaves(self):
        ref, _ = build_snowwaver_sim(optimize=False, blockers=[])
        opt, _ = build_snowwaver_sim(blockers=[])
        for lua in (ref, opt):
            lua.execute("""
                for i = 1, 15 do SW:OnUpdate(1/30) end
                _BLOCKERS[1] = NewBlocker({ x = 2, y = 0, z = -32, range = 6 })
                SW.blocker_update = true
                for i = 1, 4 do SW:OnUpdate(1/30) end
            """)
        self.assert_same_waves(ref, opt)
        for lua in (ref, opt):
            lua.execute("""
                _BLOCKERS = {}
                assert(not SW.blocker_update)
                for i = 1, 12 do SW:OnUpdate(1/30) end
            """)
        self.assert_same_waves(ref, opt)
        self.assertEqual(opt.eval("_LIVE_WAVES"), 1600)
        for lua in (ref, opt):
            lua.execute("SW.blocker_update = true; for i = 1, 16 do SW:OnUpdate(1/30) end")
        self.assert_same_waves(ref, opt)

    def test_exact_geometry_equivalence_0_of_1600_mismatches(self):
        road_fn = lambda x, z: (-2.0 <= x <= 2.0 and -20.0 <= z <= 20.0)
        lua_ref, _ = build_snowwaver_sim(optimize=False, road_fn=road_fn)
        lua_opt, res = build_snowwaver_sim(optimize=True, road_fn=road_fn)
        self.assertEqual(res, "installed")

        # Complete full pass (20 ticks) on both
        lua_ref.execute("for i = 1, 20 do SW:OnUpdate(1/30) end")
        lua_opt.execute("for i = 1, 20 do SW:OnUpdate(1/30) end")

        # Compare every single one of the 1600 grid cells!
        ref_keys = set(
            lua_ref.eval(
                "(function() local o={} for k,w in pairs(SW.waves_positions) do if w:IsValid() then o[#o+1]=k end end return o end)()"
            ).values()
        )
        opt_keys = set(
            lua_opt.eval(
                "(function() local o={} for k,w in pairs(SW.waves_positions) do if w:IsValid() then o[#o+1]=k end end return o end)()"
            ).values()
        )
        mismatches = len(ref_keys ^ opt_keys)
        self.assertEqual(mismatches, 0, f"Expected 0/1600 mismatches, got {mismatches}")
        self.assertGreater(len(ref_keys), 1000)
        self.assertLess(len(ref_keys), 1600)  # Blockers + road actually blocked cells!

    def test_stationary_findentities_3200_to_16_per_second(self):
        lua_ref, _ = build_snowwaver_sim(optimize=False, blockers=[])
        lua_opt, _ = build_snowwaver_sim(optimize=True, blockers=[])

        # Warm up initial pass
        lua_ref.execute("for i = 1, 20 do SW:OnUpdate(1/30) end; _FIND_COUNT = 0; SW.blocker_update = true")
        lua_opt.execute("for i = 1, 20 do SW:OnUpdate(1/30) end; _FIND_COUNT = 0; SW.blocker_update = true")

        ref_ticks, opt_ticks = [], []
        for _ in range(30):
            rb = lua_ref.eval("_FIND_COUNT")
            lua_ref.execute("SW:OnUpdate(1/30)")
            ref_ticks.append(lua_ref.eval("_FIND_COUNT") - rb)

            ob = lua_opt.eval("_FIND_COUNT")
            lua_opt.execute("SW:OnUpdate(1/30)")
            opt_ticks.append(lua_opt.eval("_FIND_COUNT") - ob)

        self.assertEqual(sum(ref_ticks), 3200)
        self.assertEqual(max(ref_ticks), 1700)
        self.assertEqual(sum(opt_ticks), 16)
        self.assertEqual(max(opt_ticks), 1)
        self.assertEqual(lua_opt.eval("_LIVE_WAVES"), 1600)

    def test_fast_movement_no_entity_leak_and_huge_speedup(self):
        lua_ref, _ = build_snowwaver_sim(optimize=False, blockers=[])
        lua_opt, _ = build_snowwaver_sim(optimize=True, blockers=[])

        lua_ref.execute("for i = 1, 20 do SW:OnUpdate(1/30) end; _FIND_COUNT = 0; SW.blocker_update = true")
        lua_opt.execute("for i = 1, 20 do SW:OnUpdate(1/30) end; _FIND_COUNT = 0; SW.blocker_update = true")

        for t in range(30):
            if t > 0 and t % 4 == 0:
                lua_ref.execute("TheCamera.currentpos.x = TheCamera.currentpos.x + 4")
                lua_opt.execute("TheCamera.currentpos.x = TheCamera.currentpos.x + 4")
            lua_ref.execute("SW:OnUpdate(1/30)")
            lua_opt.execute("SW:OnUpdate(1/30)")

        ref_finds = lua_ref.eval("_FIND_COUNT")
        opt_finds = lua_opt.eval("_FIND_COUNT")
        ref_waves = lua_ref.eval("_LIVE_WAVES")
        opt_waves = lua_opt.eval("_LIVE_WAVES")

        self.assertEqual(ref_finds, 3000)
        self.assertGreater(ref_waves, 1600)  # Baseline leaks >1600 waves!
        self.assertEqual(opt_finds, 30)  # At most one query per active tick, including tile changes.
        self.assertLessEqual(opt_waves, 1600)  # Zero leak!

    def test_dynamic_blocker_add_and_remove(self):
        lua, _ = build_snowwaver_sim(optimize=True, blockers=[])
        lua.execute("for i = 1, 20 do SW:OnUpdate(1/30) end")
        self.assertEqual(lua.eval("_LIVE_WAVES"), 1600)

        # Light a campfire right in the middle -> trigger blocker_update -> waves removed in Phase A!
        lua.execute("""
            local fire = { x = 0, y = 0, z = 0, range = 6 }
            fire._snowblockrange = { value = function() return fire.range end }
            fire.Transform = { GetWorldPosition = function() return fire.x, fire.y, fire.z end }
            _BLOCKERS[1] = fire
            SW.blocker_update = true
            for i = 1, 20 do SW:OnUpdate(1/30) end
        """)
        after_fire = lua.eval("_LIVE_WAVES")
        self.assertLess(after_fire, 1600)

        # Extinguish campfire -> waves grow back to 1600!
        lua.execute("""
            _BLOCKERS = {}
            SW.blocker_update = true
            for i = 1, 20 do SW:OnUpdate(1/30) end
        """)
        self.assertEqual(lua.eval("_LIVE_WAVES"), 1600)

    def test_real_master10_tilemap_equivalence(self):
        map_info = load_snapshot_tiles()
        if map_info is None:
            self.skipTest("Optional WINTERLANDS_TEST_SNAPSHOT not supplied")
        for center in ((214.6, -1077.5), (1124.0, -156.0)):
            lua_ref, _ = build_snowwaver_sim(optimize=False, map_info=map_info, center=center)
            lua_opt, _ = build_snowwaver_sim(optimize=True, map_info=map_info, center=center)
            lua_ref.execute("for i = 1, 20 do SW:OnUpdate(1/30) end")
            lua_opt.execute("for i = 1, 20 do SW:OnUpdate(1/30) end")
            ref_k = set(lua_ref.eval("(function() local o={} for k in pairs(SW.waves_positions) do o[#o+1]=k end return o end)()").values())
            opt_k = set(lua_opt.eval("(function() local o={} for k in pairs(SW.waves_positions) do o[#o+1]=k end return o end)()").values())
            self.assertEqual(ref_k ^ opt_k, set(), f"Mismatch at {center}")

    def test_presets_update_rate_idempotency_and_polarwalker_preserved(self):
        lua_m, _ = build_snowwaver_sim(optimize=True, blockers=[], opts={"grid_preset": "medium", "update_rate": 2})
        lua_m.execute("for i = 1, 20 do SW:OnUpdate(1/30) end")
        self.assertEqual(lua_m.eval("_LIVE_WAVES"), 28 * 28)
        self.assertEqual(lua_m.eval("_LAST_TASK_PERIOD"), 2)
        self.assertTrue(lua_m.eval("TUNING.POLAR_WAVES_ENABLED"))

        # Idempotent double install
        res2 = lua_m.globals()._OPT_MOD.Install(lua_m.globals(), lua_m.globals().SW, None, None)
        self.assertEqual(res2, "inert: already installed")

        # Light preset
        lua_l, _ = build_snowwaver_sim(optimize=True, blockers=[], opts={"grid_preset": "light"})
        lua_l.execute("for i = 1, 20 do SW:OnUpdate(1/30) end")
        self.assertEqual(lua_l.eval("_LIVE_WAVES"), 24 * 24)

        # PolarWalker all 5 mechanics stay 100% active (POLAR_WAVES_ENABLED = true)
        pw_lua = LuaRuntime(unpack_returned_tuples=True)
        pw_lua.execute(game("class.lua"))
        pw_lua.globals()._pw_src = read_text(WL_ROOT / "scripts" / "components" / "polarwalker.lua")
        pw_lua.execute("""
            TUNING = { POLAR_WAVES_ENABLED = true, POLAR_SLOWMULT = 0.6, POLAR_SLOWTIME = 8, POLAR_SNOW_DEBUFF_DEPTH = 0.05 }
            math.clamp = function(x, lo, hi) return math.max(lo, math.min(hi, x)) end
            function HasPolarSnowImmunity() return false end
            function HasPolarDebuffImmunity() return false end
            function GetTime() return 10 end
            TheWorld = { ismastersim = true, Map = {
                IsPolarSnowAtPoint = function() return true end,
                IsPolarSnowBlocked = function() return false end,
                IsOceanTileAtPoint = function() return false end,
            }}
            local PolarWalker = assert(loadstring(_pw_src, "@polarwalker.lua"))()
            _SPEED = 1.0; _DEBUFF = false; _UNLOCKED = false; _NEAR = false; _UPDATING = false
            local inst = {
                HasTag = function() return false end,
                GetPosition = function() return { x=0, y=0, z=0 } end,
                Transform = { GetWorldPosition = function() return 0, 0, 0 end },
                StartUpdatingComponent = function() _UPDATING = true end,
                StopUpdatingComponent = function() _UPDATING = false end,
                DoTaskInTime = function(_, _, fn) fn() end,
                PushEvent = function() end,
                AddDebuff = function(_, n) if n == "buff_polarwetness" then _DEBUFF = true end end,
                deepinhighsnow = { value = function() return false end, set = function() end },
                nearhighsnow = { value = function() return _NEAR end, set = function(_, v) _NEAR = v end },
                components = {
                    moisture = {},
                    builder = {
                        KnowsRecipe = function() return _UNLOCKED end,
                        CanLearn = function() return true end,
                        UnlockRecipe = function(_, r) if r == "polar_dryice" then _UNLOCKED = true end end,
                    },
                    locomotor = {
                        WantsToMoveForward = function() return true end,
                        SetExternalSpeedMultiplier = function(_, _, _, m) _SPEED = m end,
                        RemoveExternalSpeedMultiplier = function() _SPEED = 1.0 end,
                    },
                },
            }
            PW = PolarWalker(inst)
            PW:OnEntityWake()
            for i = 1, 30 do if _UPDATING then PW:OnUpdate(1/30) end end
        """)
        self.assertTrue(pw_lua.eval("_UPDATING"))
        self.assertGreater(pw_lua.eval("PW.snowdepth"), 0)
        self.assertLess(pw_lua.eval("_SPEED"), 1.0)
        self.assertTrue(pw_lua.eval("_DEBUFF"))
        self.assertTrue(pw_lua.eval("_UNLOCKED"))
        self.assertTrue(pw_lua.eval("_NEAR"))

    def test_mutants_killed(self):
        src = read_text(ROOT / "runtime" / "snowwaver_opt.lua")
        road_fn = lambda x, z: (-2.0 <= x <= 2.0 and -20.0 <= z <= 20.0)
        lua_ref, _ = build_snowwaver_sim(optimize=False, road_fn=road_fn)
        lua_ref.execute("for i = 1, 20 do SW:OnUpdate(1/30) end")
        ref_keys = set(
            lua_ref.eval("(function() local o={} for k,w in pairs(SW.waves_positions) do if w:IsValid() then o[#o+1]=k end end return o end)()").values()
        )

        # M1: shrink query radius -> misses corner blocker -> geometry mismatch > 0
        m1 = src.replace("half_diag + M.SNOWBLOCKER_DIST + 1", "half_diag - 20")
        self.assertNotEqual(m1, src)
        lua1, _ = build_snowwaver_sim(optimize=True, opt_src=m1, road_fn=road_fn)
        lua1.execute("for i = 1, 20 do SW:OnUpdate(1/30) end")
        k1 = set(lua1.eval("(function() local o={} for k in pairs(SW.waves_positions) do o[#o+1]=k end return o end)()").values())
        self.assertGreater(len(ref_keys ^ k1), 0)

        # M2: drop RoadManager check -> geometry mismatch > 0
        m2 = src.replace("rm:IsOnRoad(x, 0, z)", "false")
        self.assertNotEqual(m2, src)
        lua2, _ = build_snowwaver_sim(optimize=True, opt_src=m2, road_fn=road_fn)
        lua2.execute("for i = 1, 20 do SW:OnUpdate(1/30) end")
        k2 = set(lua2.eval("(function() local o={} for k in pairs(SW.waves_positions) do o[#o+1]=k end return o end)()").values())
        self.assertGreater(len(ref_keys ^ k2), 0)

        # M3: disable OOB prune on tile change -> fast movement leaks > 1600 waves!
        m3 = src.replace("if tile_changed and self.last_tile[1] ~= nil then", "if false then")
        self.assertNotEqual(m3, src)
        lua3, _ = build_snowwaver_sim(optimize=True, opt_src=m3, blockers=[])
        lua3.execute("for i = 1, 20 do SW:OnUpdate(1/30) end; SW.blocker_update = true")
        for t in range(30):
            if t > 0 and t % 4 == 0:
                lua3.execute("TheCamera.currentpos.x = TheCamera.currentpos.x + 4")
            lua3.execute("SW:OnUpdate(1/30)")
        self.assertGreater(lua3.eval("_LIVE_WAVES"), 1600)

        # M4: skip final blocker revalidation -> campfire no longer removes existing waves
        m4 = src.replace(", cz + half_z, IsInSnow)", ", cz + half_z)")
        self.assertNotEqual(m4, src)
        lua4, _ = build_snowwaver_sim(optimize=True, opt_src=m4, blockers=[])
        lua4.execute("for i = 1, 20 do SW:OnUpdate(1/30) end")
        lua4.execute("""
            local fire = { x = 0, y = 0, z = 0, range = 6 }
            fire._snowblockrange = { value = function() return fire.range end }
            fire.Transform = { GetWorldPosition = function() return fire.x, fire.y, fire.z end }
            _BLOCKERS[1] = fire
            SW.blocker_update = true
            for i = 1, 20 do SW:OnUpdate(1/30) end
        """)
        self.assertEqual(lua4.eval("_LIVE_WAVES"), 1600)

        # M5: remove SNOWBLOCKER_DIST 10u cap -> large range=14 blocker diverges from Map:IsPolarSnowBlocked!
        m5 = src.replace("local eff = range > max_d and max_d or range", "local eff = range")
        self.assertNotEqual(m5, src)
        lua5, _ = build_snowwaver_sim(optimize=True, opt_src=m5, road_fn=road_fn)
        lua5.execute("for i = 1, 20 do SW:OnUpdate(1/30) end")
        k5 = set(lua5.eval("(function() local o={} for k in pairs(SW.waves_positions) do o[#o+1]=k end return o end)()").values())
        self.assertGreater(len(ref_keys ^ k5), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
