from pathlib import Path

import pytest
import numpy as np
import rasterio
from rasterio.warp import transform_bounds
from stl import mesh as stl_mesh

from core.clip_dem import reproject_dem
from core.terrain2stl import dem_to_stl

from conftest import DEM_WEST, DEM_SOUTH, DEM_EAST, DEM_NORTH


def load_stl(path):
    return stl_mesh.Mesh.from_file(str(path))


def expected_triangle_count(rows, cols):
    surface = 2 * (rows - 1) * (cols - 1)
    perimeter = 2 * (rows + cols - 2)
    sides = 2 * perimeter
    base_fan = perimeter
    return surface + sides + base_fan


def web_mercator_subbox():
    """A central sub-box of the DEM footprint, expressed in EPSG:3857."""
    west, south, east, north = transform_bounds(
        "EPSG:4326", "EPSG:3857", DEM_WEST, DEM_SOUTH, DEM_EAST, DEM_NORTH, densify_pts=21
    )
    x_pad = (east - west) / 4
    y_pad = (north - south) / 4
    return (
        west + x_pad,
        east - x_pad,
        south + y_pad,
        north - y_pad,
    )  # xmin, xmax, ymin, ymax


class TestDemToStlWithBounds:
    """Deterministic path: bounds tuple -> clip_dem_to_extent."""

    Z_SCALE = 0.1
    XY_SCALE = 0.4
    BASE_HEIGHT = 2.0
    BORDER = 2

    def make_model(self, dem_tiff, tmp_path, **overrides):
        stl_path = tmp_path / "model.stl"
        kwargs = dict(
            z_scale=self.Z_SCALE,
            xy_scale=self.XY_SCALE,
            max_dimension_mm=0,
            base_height=self.BASE_HEIGHT,
            min_height_m=0.0,
            border=self.BORDER,
        )
        kwargs.update(overrides)
        dem_to_stl(
            str(dem_tiff),
            web_mercator_subbox(),
            str(stl_path),
            **kwargs,
        )
        return stl_path

    def test_creates_valid_stl_file(self, dem_tiff, tmp_path):
        stl_path = self.make_model(dem_tiff, tmp_path)

        assert stl_path.exists()
        m = load_stl(stl_path)
        assert m.vectors.shape[0] > 0

    def test_triangle_count_matches_grid_topology(self, dem_tiff, tmp_path):
        stl_path = self.make_model(dem_tiff, tmp_path)

        # The intermediate clipped raster dem_to_stl produced lives next to the input
        clipped = Path(dem_tiff).parent / "dem_clipped.tif"
        with rasterio.open(clipped) as src:
            rows, cols = src.read(1).shape
        rows += 2 * self.BORDER
        cols += 2 * self.BORDER

        m = load_stl(stl_path)
        assert m.vectors.shape[0] == expected_triangle_count(rows, cols)

    def test_model_dimensions_in_mm(self, dem_tiff, tmp_path):
        stl_path = self.make_model(dem_tiff, tmp_path)

        clipped = Path(dem_tiff).parent / "dem_clipped.tif"
        with rasterio.open(clipped) as src:
            rows, cols = src.read(1).shape
        rows += 2 * self.BORDER
        cols += 2 * self.BORDER

        m = load_stl(stl_path)
        all_pts = m.vectors.reshape(-1, 3)
        assert all_pts[:, 0].max() == pytest.approx((cols - 1) * self.XY_SCALE)
        assert all_pts[:, 1].max() == pytest.approx((rows - 1) * self.XY_SCALE)
        assert all_pts[:, 0].min() == pytest.approx(0.0)
        assert all_pts[:, 1].min() == pytest.approx(0.0)

    def test_base_sits_at_z_zero_and_surface_above_it(self, dem_tiff, tmp_path):
        stl_path = self.make_model(dem_tiff, tmp_path)

        m = load_stl(stl_path)
        all_pts = m.vectors.reshape(-1, 3)
        z = all_pts[:, 2]
        assert z.min() == pytest.approx(0.0)
        assert z.max() > self.BASE_HEIGHT  # relief above the base

    def test_z_scale_and_base_height_are_applied(self, dem_tiff, tmp_path):
        stl_path = self.make_model(dem_tiff, tmp_path)

        clipped = Path(dem_tiff).parent / "dem_clipped.tif"
        with rasterio.open(clipped) as src:
            max_elev = src.read(1).max()

        m = load_stl(stl_path)
        z = m.vectors.reshape(-1, 3)[:, 2]
        expected_max = max_elev * self.Z_SCALE + self.BASE_HEIGHT
        assert z.max() == pytest.approx(expected_max, rel=1e-4)

    def test_border_grows_the_model(self, dem_tiff, tmp_path):
        stl_no_border = self.make_model(dem_tiff, tmp_path, border=0)
        m_no = load_stl(stl_no_border)
        stl_border = self.make_model(dem_tiff, tmp_path, border=3)
        m_b = load_stl(stl_border)
        assert m_b.vectors.shape[0] > m_no.vectors.shape[0]

        x_no = m_no.vectors.reshape(-1, 3)[:, 0]
        x_b = m_b.vectors.reshape(-1, 3)[:, 0]
        # 3 px border on each side -> 6 extra pixels of width
        assert (x_b.max() - x_no.max()) == pytest.approx(
            6 * self.XY_SCALE, abs=self.XY_SCALE
        )

    def test_min_height_clamps_low_elevations(self, dem_tiff, tmp_path):
        # min_height_m=0 keeps the synthetic DEM intact; raise it above every
        # elevation in the clipped area and the surface should flatten to base_height
        stl_path = self.make_model(dem_tiff, tmp_path, min_height_m=5000.0)

        m = load_stl(stl_path)
        z = m.vectors.reshape(-1, 3)[:, 2]
        assert z.max() == pytest.approx(self.BASE_HEIGHT, rel=1e-4)

    def test_mesh_is_watertight(self, dem_tiff, tmp_path):
        stl_path = self.make_model(dem_tiff, tmp_path)

        import pyvista as pv

        mesh_pv = pv.read(str(stl_path))
        assert mesh_pv.is_manifold


class TestDemToStlWithGeojson:
    """End-to-end path: GeoJSON cutline -> clip_dem_to_geojson."""

    def test_creates_valid_stl_from_geojson(self, dem_tiff, geojson_file, tmp_path):
        stl_path = tmp_path / "model.stl"
        dem_to_stl(
            str(dem_tiff),
            str(geojson_file),
            str(stl_path),
            z_scale=0.1,
            xy_scale=0.4,
            max_dimension_mm=8,
            base_height=2.0,
            min_height_m=0.0,
            border=0,
        )

        assert stl_path.exists()
        m = load_stl(stl_path)
        assert m.vectors.shape[0] > 0
        z = m.vectors.reshape(-1, 3)[:, 2]
        assert z.min() == pytest.approx(0.0)
        assert z.max() > 2.0

    def test_geojson_path_as_path_object(self, dem_tiff, geojson_file, tmp_path):
        stl_path = tmp_path / "model.stl"
        dem_to_stl(
            str(dem_tiff),
            geojson_file,
            str(stl_path),
            z_scale=0.1,
            xy_scale=0.4,
            max_dimension_mm=8,
        )
        assert stl_path.exists()

    def test_cutline_areas_outside_polygon_get_nodata(self, dem_tiff, geojson_file, tmp_path):
        # With a cutline, pixels outside the polygon are nodata; dem_to_stl then
        # clamps them to min_height_m so the mesh stays printable.
        stl_path = tmp_path / "model.stl"
        dem_to_stl(
            str(dem_tiff),
            str(geojson_file),
            str(stl_path),
            z_scale=0.1,
            xy_scale=0.4,
            max_dimension_mm=8,
            min_height_m=0.0,
        )

        assert stl_path.exists()
        m = load_stl(stl_path)
        z = m.vectors.reshape(-1, 3)[:, 2]
        assert np.isfinite(z).all()
        assert z.min() == pytest.approx(0.0)


class TestReprojectedIntermediate:
    def test_reprojected_tiff_is_created_next_to_input(self, dem_tiff, geojson_file, tmp_path):
        stl_path = tmp_path / "model.stl"
        dem_to_stl(
            str(dem_tiff),
            str(geojson_file),
            str(stl_path),
            z_scale=0.1,
            xy_scale=0.4,
            max_dimension_mm=8,
        )

        reprojected = Path(dem_tiff).parent / "dem_reprojected.tif"
        assert reprojected.exists()
        with rasterio.open(reprojected) as src:
            assert src.crs.to_epsg() == 3857
