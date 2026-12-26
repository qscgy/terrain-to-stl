import json
import sys
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_bounds

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

# Synthetic DEM footprint (EPSG:4326) and grid size
DEM_WEST, DEM_SOUTH, DEM_EAST, DEM_NORTH = -105.30, 39.95, -105.20, 40.05
DEM_ROWS, DEM_COLS = 24, 30

# Clip polygon sits inside the DEM footprint
POLY_WEST, POLY_SOUTH, POLY_EAST, POLY_NORTH = -105.28, 39.97, -105.22, 40.03


def make_elevation(rows, cols):
    """Deterministic elevation: rises 5 m per row, 0.5 m per column."""
    r = np.arange(rows, dtype=np.float32).reshape(-1, 1)
    c = np.arange(cols, dtype=np.float32).reshape(1, -1)
    return r * 5.0 + c * 0.5


@pytest.fixture
def dem_tiff(tmp_path):
    """A small synthetic DEM GeoTIFF in EPSG:4326."""
    path = tmp_path / "dem.tif"
    transform = from_bounds(
        DEM_WEST, DEM_SOUTH, DEM_EAST, DEM_NORTH, DEM_COLS, DEM_ROWS
    )
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=DEM_ROWS,
        width=DEM_COLS,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=transform,
    ) as dst:
        dst.write(make_elevation(DEM_ROWS, DEM_COLS), 1)
    return path


@pytest.fixture
def geojson_file(tmp_path):
    """A GeoJSON polygon covering the central part of the synthetic DEM."""
    geometry = {
        "type": "Polygon",
        "coordinates": [
            [
                [POLY_WEST, POLY_SOUTH],
                [POLY_EAST, POLY_SOUTH],
                [POLY_EAST, POLY_NORTH],
                [POLY_WEST, POLY_NORTH],
                [POLY_WEST, POLY_SOUTH],
            ]
        ],
    }
    path = tmp_path / "area.geojson"
    path.write_text(
        json.dumps(
            {
                "type": "FeatureCollection",
                "features": [{"type": "Feature", "geometry": geometry}],
            }
        )
    )
    return path
