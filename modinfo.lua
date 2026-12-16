local zh = locale == "zh" or locale == "zht" or locale == "zhr"
local zht = locale == "zht"

name = zht and "永冬之地雪浪優化（僅客戶端）Winterlands Snow Wave Optimizer"
	or (zh and "永冬之地雪浪优化（仅客户端）Winterlands Snow Wave Optimizer"
	or "The Winterlands — Snow Wave Optimizer (Client-Only)")

description = zh and [[???????????????????????????????????????????????????????]]
	or [[Client-side snow wave optimization for The Winterlands. Shares one blocker query per batch, checks existing waves at the end of each pass, and prunes waves outside the grid when the camera crosses a tile. Leaves The Winterlands' snow-wave setting in control.]]

author = "IsaacNetero"
version = "0.1.1"

forumthread = ""

api_version = 10
api_version_dst = 10
icon_atlas = "modicon.xml"
icon = "modicon.tex"

dst_compatible = true
dont_starve_compatible = false
reign_of_giants_compatible = false
shipwrecked_compatible = false
hamlet_compatible = false

client_only_mod = true
all_clients_require_mod = false

-- Loads after The Winterlands (default priority 0) so AddComponentPostInit("snowwaver") wraps its component cleanly.
priority = -200

configuration_options = {
	{
		name = "grid_preset",
		label = zh and "雪浪网格密度" or "Snow wave grid size",
		hover = zh and "默认 40x40（与原版画面完全一致，仅做算法缓存优化）。较小网格可进一步减少客户端精灵数量（适合关闭多线程渲染时）。"
			or "The default 40x40 matches the original grid size. Smaller grids render fewer waves.",
		options = {
			{ description = zh and "原版 40x40（推荐）" or "Original 40x40 (Recommended)", data = "default" },
			{ description = zh and "中等 28x28（-51% 精灵）" or "Medium 28x28 (-51% sprites)", data = "medium" },
			{ description = zh and "轻量 24x24（-64% 精灵）" or "Light 24x24 (-64% sprites)", data = "light" },
		},
		default = "default",
	},
	{
		name = "update_rate",
		label = zh and "定期刷新间隔" or "Periodic refresh interval",
		hover = zh and "静态火源阻挡刷新间隔（铲雪与跨地皮始终即时更新）。默认沿用 The Winterlands 的 1 秒。"
			or "Interval for periodic fire-blocker refresh (shoveling and crossing tiles always update immediately). Default uses The Winterlands' 1s.",
		options = {
			{ description = zh and "默认（1秒）" or "Default (1s)", data = 0 },
			{ description = zh and "2秒" or "2s", data = 2 },
			{ description = zh and "3秒" or "3s", data = 3 },
		},
		default = 0,
	},
}
