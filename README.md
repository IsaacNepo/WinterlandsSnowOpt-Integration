# Winterlands Snow Wave Optimizer

A client-side optimization of The Winterlands' snow-wave component. The default grid stays at 40 × 40. Each active batch shares a single blocker query, and the last batch checks existing waves again so moving blockers are picked up even without a dirty event. Crossing a tile prunes waves left outside the new grid.

## Integrating into The Winterlands

The implementation is in [runtime/snowwaver_opt.lua](runtime/snowwaver_opt.lua). The standalone mod wires it up in [modmain.lua](modmain.lua) with AddComponentPostInit. For native integration, the pieces to port are the batch query, the final wave check, and the pruning on tile changes. Keep snow-wave scheduling, the default grid, and the PolarWalker settings under The Winterlands' control. Once integrated, use either the native implementation or the standalone hook in a client session.

IsaacNetero gives ADM permission to copy, adapt, and distribute this project's Lua and tests as part of The Winterlands. The tests use locally installed game and Workshop scripts. This repository does not include those scripts or any save data.

## Testing

Install lupa and point the tests at the local DST bundle and The Winterlands mod directory. Example in PowerShell:

```powershell
$env:DST_SCRIPTS_ZIP = 'path/to/Dont Starve Together/data/databundles/scripts.zip'
$env:WINTERLANDS_MOD_DIR = 'path/to/steamapps/workshop/content/322330/3383047161'
python -m unittest discover -s tests -v
```

Optionally set WINTERLANDS_TEST_SNAPSHOT to an unpacked world snapshot to run the tilemap comparison. The rest of the suite uses synthetic tiles. Tested with Lua 5.1 bindings and The Winterlands 1.4.12.

In the simulated 40 × 40 scan, the candidate used 16 blocker queries per stationary pass versus 3,200 in the upstream case, with a peak of one query per tick versus 1,700. The tests also exercise a blocker entering, moving, or leaving mid-pass and check the final set of waves against The Winterlands. These figures count queries in the offline harness. The 0.1.1 handoff has not been benchmarked in a live client.