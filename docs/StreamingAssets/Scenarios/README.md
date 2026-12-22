# Scripted Scenarios

Built-in scenarios live in one folder per scenario under this directory. Custom scenarios use the same structure under:

`Application.persistentDataPath/Scenarios/<scenario-id>/`

Each folder contains `scenario.json` and one CSV per tornado. Format version 1 supports:

- Compass headings in degrees clockwise from north.
- Distances in kilometers.
- Ground speed in miles per hour.
- Ground-level tornado width in meters.
- Fujita intensity ratings from 0 through 5.
- Bottom ratio as ground width divided by top width, from 0.35 through 1.0.

The optional `location` block contains `latitude`, `longitude`, and `utcOffset`. Scripted scenarios apply all three values to Enviro 3 so its sun and lighting match the scenario's local date and time. The UTC offset must include daylight-saving time where applicable.

Track CSV header:

```csv
Heading,Distance,Speed,Width,Intensity,BottomRatio
```

Every row is a path leg. Position follows that row's heading and distance. Heading changes take the shortest turn at a constant 3 degrees per second. Width, intensity, and bottom ratio interpolate from the previous row into the current row. The first leg starts at zero width and zero wind, then reaches the first row's values at the end of its distance. End a tornado with a final row whose width and intensity are zero.

Negative speeds are invalid. A zero speed on a moving row is loaded as `0.5 mph`; the final all-zero dissipation marker remains at zero. Scenario top diameter (`Width / BottomRatio`) cannot exceed 6400 m.

Before touchdown, the tornado renderer scans the complete track for its maximum top width (`Width / BottomRatio`). The wall cloud is sized to at least 125% of that width. The storm begins behind the touchdown point along the reverse of the first heading, then travels at the first row's ground speed so it reaches touchdown exactly when the delay ends. During `touchdownDelayMinutes`, the storm cell forms over the first 60% of the delay and the wall cloud forms over the remaining 40%. The funnel begins at zero width and wind when the delay ends.

`map.widthKm` can require an exact map size or act as a minimum when `requireExactSize` is false. `map.roadNetwork` selects the procedural road-network palette exposed by the scenario menu. The map is generated before gameplay starts, with progress shown in the scenario browser. The loader rejects tracks that leave the declared map.

Time compression is selected in the scenario browser rather than stored in scenario files. It ranges from `1.00x` through `2.50x` in `0.25x` increments. Compression shortens every track leg and its duration by the selected factor while preserving the CSV ground speed. For example, a 30 mph tornado remains a 30 mph tornado at `2.00x`, but travels half the authored distance in half the real time. Scenario date/time and touchdown scheduling still advance at the selected compression rate.

The generated map and authored horizontal coordinates are scaled by the same factor. A 50 km scenario therefore generates a 20 km map at `2.50x` (rounded up to whole map tiles when necessary).

Preview mode generates a map at half the authored width and compresses track coordinates and segment distances by the same factor. It advances the scenario timeline at `40x`, while tornado width, intensity, reported ground speed, and wind-field calculations continue to use the authored values.

`playerSpawn.xM` and `playerSpawn.yM` set the player's initial horizontal position in the authored `1.00x` coordinate space. Scenario Y maps to Unity world Z because gameplay uses the X/Z ground plane. Time compression scales this position with the generated map.
