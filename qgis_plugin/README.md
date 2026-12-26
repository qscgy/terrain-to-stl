# Terrain to STL — QGIS Plugin

Convert DEM (Digital Elevation Model) raster layers directly to 3D-printable STL models from within QGIS.

## Features

- Pick any raster layer loaded in your QGIS project as the DEM source
- Clip to: current canvas extent, full layer extent, or a hand-drawn rectangle
- Adjustable vertical exaggeration (Z scale)
- Adjustable horizontal resolution (mm/pixel)
- Maximum print dimension constraint
- Configurable base height and border
- Minimum elevation clamping (flatten oceans/voids)
- Runs in a background thread — QGIS stays responsive
- Progress bar in the QGIS message bar
- No extra Python dependencies required (uses GDAL bundled with QGIS)

## Installation

### Option 1: Deploy directly (development)

```bash
cd qgis_plugin
make deploy
```

Then restart QGIS (or use the **Plugin Reloader** plugin).

### Option 2: Install from ZIP

```bash
cd qgis_plugin
make zip
```

Then in QGIS: **Plugins → Manage and Install Plugins → Install from ZIP** and select `terrain_to_stl.zip`.

### Option 3: Manual copy

Copy the `terrain_to_stl/` directory to your QGIS plugins folder:

- **macOS (QGIS 4.x):** `~/Library/Application Support/QGIS/QGIS4/profiles/default/python/plugins/`
- **macOS (QGIS 3.x):** `~/Library/Application Support/QGIS/QGIS3/profiles/default/python/plugins/`
- **Linux:** `~/.local/share/QGIS/QGIS3/profiles/default/python/plugins/`
- **Windows:** `%APPDATA%\QGIS\QGIS3\profiles\default\python\plugins\`

> **Note:** The profile path includes the QGIS major version (`QGIS3` vs `QGIS4`). To find your exact path, check which directory your other installed plugins live in, or run this in your QGIS Python console:
> ```python
> from qgis.core import QgsApplication
> print(QgsApplication.qgisSettingsDirPath())
> ```

## Usage

1. Load a DEM GeoTIFF into QGIS (drag-and-drop or **Layer → Add Layer → Add Raster Layer**)
2. Zoom/pan to your area of interest
3. Click the **Terrain to STL** toolbar button (or **Plugins → Terrain to STL → Export Terrain to STL**)
4. Choose your settings:
   - **DEM Layer:** which raster to use
   - **Clip Extent:** canvas extent, full layer, or draw a rectangle
   - **Output:** where to save the STL
   - **Z Scale:** vertical exaggeration (default 0.006 mm/m)
   - **XY Scale:** horizontal resolution in mm/pixel (default 0.4, should be >= nozzle diameter)
   - **Max Dimension:** resize to fit within this many mm (default 160mm, 0 = no limit)
   - **Base Height:** thickness of the flat base in mm (default 2.0)
   - **Min Height:** clamp elevations below this (default -50m, useful for oceans)
   - **Border:** pixels of flat border around the model (default 20)
5. Click **Export STL**

## Parameters Guide

| Parameter | Default | Description |
|-----------|---------|-------------|
| Z Scale | 0.006 mm/m | Vertical scale. Higher = more exaggerated terrain. 0.006 means 1000m elevation = 6mm height. |
| XY Scale | 0.4 mm/px | Horizontal resolution. Should be >= your 3D printer nozzle diameter (typically 0.4mm). |
| Max Dimension | 160 mm | Resizes the model so its longest side fits within this. Set to 0 to disable. |
| Base Height | 2.0 mm | Thickness of the flat base under the terrain. |
| Min Height | -50 m | Elevations below this are clamped. Use 0 to flatten oceans to sea level. |
| Border | 20 px | Flat border around the model edge. Helps with bed adhesion. |

## Requirements

- QGIS 3.22 or later (tested with QGIS 4.2.3)
- No additional Python packages needed — uses GDAL/numpy bundled with QGIS
- Optional: `pyvista` for 3D preview (not required for STL export)

## Development

The plugin structure:

```
terrain_to_stl/
├── __init__.py              # Entry point (classFactory)
├── metadata.txt             # Plugin metadata
├── terrain_to_stl_plugin.py # Main plugin class (toolbar, menu, worker thread)
├── terrain_to_stl_dialog.py # Dialog UI (built programmatically)
├── icon.png                 # Plugin icon
└── core/
    ├── __init__.py
    ├── clip_dem.py          # GDAL-based reprojection and clipping
    └── terrain2stl.py       # Mesh generation and STL writing
```

The core modules are refactored from the original `terrain-to-stl` CLI tool:
- `rasterio` replaced with `osgeo.gdal` (bundled with QGIS)
- `PIL` resize replaced with `gdal.Warp`
- `pyvista` made optional (falls back to manual binary STL writer)
- `argparse`/`__main__` removed
- Added `progress_callback` for QGIS progress bar integration
- Intermediate files written to temp directory (no pollution of user data dirs)
