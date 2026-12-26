from pathlib import Path

import pytest
import rasterio
from rasterio.warp import transform_bounds

from core.clip_dem import clip_dem_to_extent, clip_dem_to_geojson, reproject_dem

from conftest import DEM_WEST, DEM_SOUTH, DEM_EAST, DEM_NORTH, POLY_WEST, POLY_SOUTH, POLY_EAST, POLY_NORTH


class TestReprojectDem:
    def test_returns_output_path_and_creates_file(self, dem_tiff, tmp_path):
        out = tmp_path / "reprojected.tif"
        result = reproject_dem(str(dem_tiff), str(out))

        assert Path(result) == out
        assert out.exists()

    def test_default_target_crs_is_web_mercator(self, dem_tiff, tmp_path):
        out = tmp_path / "reprojected.tif"
        reproject_dem(str(dem_tiff), str(out))

        with rasterio.open(out) as src:
            assert src.crs.to_epsg() == 3857

    def test_custom_target_crs(self, dem_tiff, tmp_path):
        out = tmp_path / "reprojected_utm.tif"
        reproject_dem(str(dem_tiff), str(out), target_crs="EPSG:32613")

        with rasterio.open(out) as src:
            assert src.crs.to_epsg() == 32613

    def test_elevation_values_are_preserved(self, dem_tiff, tmp_path):
        out = tmp_path / "reprojected.tif"
        reproject_dem(str(dem_tiff), str(out))

        with rasterio.open(dem_tiff) as src:
            original_max = src.read(1).max()
        with rasterio.open(out) as src:
            data = src.read(1)
        # Bilinear resampling keeps elevations close; allow small tolerance
        assert data.min() >= 0
        assert data.max() == pytest.approx(original_max, abs=2.0)


class TestClipDemToExtent:
    EXTENT = (POLY_WEST, POLY_EAST, POLY_SOUTH, POLY_NORTH)  # xmin, xmax, ymin, ymax

    def test_returns_output_path_and_creates_file(self, dem_tiff, tmp_path):
        out = tmp_path / "clipped.tif"
        result = clip_dem_to_extent(str(dem_tiff), self.EXTENT, str(out))

        assert Path(result) == out
        assert out.exists()

    def test_output_bounds_match_extent(self, dem_tiff, tmp_path):
        out = tmp_path / "clipped.tif"
        clip_dem_to_extent(str(dem_tiff), self.EXTENT, str(out))

        with rasterio.open(out) as src:
            b = src.bounds
        # projWin snaps to pixels; allow up to one source pixel of slack
        pixel = (DEM_EAST - DEM_WEST) / 30
        assert b.left >= POLY_WEST - pixel
        assert b.right <= POLY_EAST + pixel
        assert b.bottom >= POLY_SOUTH - pixel
        assert b.top <= POLY_NORTH + pixel
        assert b.right > b.left
        assert b.top > b.bottom

    def test_clipping_shrinks_the_raster(self, dem_tiff, tmp_path):
        out = tmp_path / "clipped.tif"
        clip_dem_to_extent(str(dem_tiff), self.EXTENT, str(out))

        with rasterio.open(dem_tiff) as src:
            original_shape = src.read(1).shape
        with rasterio.open(out) as src:
            clipped_shape = src.read(1).shape
        assert clipped_shape[0] < original_shape[0]
        assert clipped_shape[1] < original_shape[1]

    def test_default_output_name(self, dem_tiff):
        result = clip_dem_to_extent(str(dem_tiff), self.EXTENT, None)

        expected = Path(dem_tiff).parent / "dem_clipped.tif"
        assert Path(result) == expected
        assert expected.exists()


class TestClipDemToGeojson:
    def test_returns_output_path_and_creates_file(self, dem_tiff, geojson_file, tmp_path):
        out = tmp_path / "clipped.tif"
        result = clip_dem_to_geojson(str(dem_tiff), str(geojson_file), str(out))

        assert Path(result) == out
        assert out.exists()

    def test_accepts_path_geojson(self, dem_tiff, geojson_file, tmp_path):
        out = tmp_path / "clipped.tif"
        clip_dem_to_geojson(str(dem_tiff), geojson_file, str(out))

        assert out.exists()

    def test_output_is_in_web_mercator(self, dem_tiff, geojson_file, tmp_path):
        out = tmp_path / "clipped.tif"
        clip_dem_to_geojson(str(dem_tiff), str(geojson_file), str(out))

        with rasterio.open(out) as src:
            assert src.crs.to_epsg() == 3857

    def test_nodata_is_set(self, dem_tiff, geojson_file, tmp_path):
        out = tmp_path / "clipped.tif"
        clip_dem_to_geojson(str(dem_tiff), str(geojson_file), str(out), nodata=-9999)

        with rasterio.open(out) as src:
            assert src.nodata == -9999

    def test_output_is_resized_to_max_dimension(self, dem_tiff, geojson_file, tmp_path):
        out = tmp_path / "clipped.tif"
        clip_dem_to_geojson(
            str(dem_tiff),
            str(geojson_file),
            str(out),
            max_dimension_mm=8,
            resolution=0.4,
        )

        with rasterio.open(out) as src:
            rows, cols = src.read(1).shape
        # Requested 8 mm / 0.4 mm-per-pixel = 20 px on the long axis.
        # cropToCutline can shift dimensions by a pixel or two, so allow slack.
        assert max(rows, cols) <= 25
        assert min(rows, cols) >= 15

    def test_output_covers_only_the_polygon_area(self, dem_tiff, geojson_file, tmp_path):
        out = tmp_path / "clipped.tif"
        clip_dem_to_geojson(str(dem_tiff), str(geojson_file), str(out))

        with rasterio.open(out) as src:
            b = src.bounds
            # Allow a few output pixels of slack for cutline cropping
            slack = 5 * max(src.res)
        west, south, east, north = transform_bounds(
            "EPSG:4326",
            "EPSG:3857",
            POLY_WEST,
            POLY_SOUTH,
            POLY_EAST,
            POLY_NORTH,
            densify_pts=21,
        )
        assert b.left >= west - slack
        assert b.right <= east + slack
        assert b.bottom >= south - slack
        assert b.top <= north + slack

    def test_default_output_name(self, dem_tiff, geojson_file):
        result = clip_dem_to_geojson(str(dem_tiff), str(geojson_file), None)

        expected = Path(dem_tiff).parent / "dem_clipped.tif"
        assert Path(result) == expected
        assert expected.exists()
