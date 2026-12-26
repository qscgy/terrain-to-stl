"""
Core DEM-to-STL conversion logic for the Terrain to STL QGIS plugin.
"""

from pathlib import Path
import os
import tempfile

import numpy as np
from osgeo import gdal

from .clip_dem import (
    clip_dem_to_geojson,
    clip_dem_to_extent,
    reproject_dem,
    read_dem_as_array,
)

try:
    import pyvista as pv
    HAS_PYVISTA = True
except ImportError:
    HAS_PYVISTA = False


def _resize_array_gdal(elevation, new_width, new_height, nodata):
    """Resize a numpy array using GDAL Translate (avoids PIL dependency).

    Uses gdal.Translate with width/height options, which does not require
    georeferencing on the intermediate file.
    """
    tmp_dir = tempfile.mkdtemp()
    tmp_in = os.path.join(tmp_dir, "in.tif")
    tmp_out = os.path.join(tmp_dir, "out.tif")

    driver = gdal.GetDriverByName("GTiff")
    rows, cols = elevation.shape
    ds = driver.Create(tmp_in, cols, rows, 1, gdal.GDT_Float32)
    ds.GetRasterBand(1).WriteArray(elevation)
    ds.GetRasterBand(1).SetNoDataValue(nodata if nodata is not None else -9999)
    # Set a minimal geotransform so GDAL is happy
    ds.SetGeoTransform([0, 1, 0, 0, 0, 1])
    ds = None

    gdal.Translate(tmp_out, tmp_in, width=new_width, height=new_height,
                   resampleAlg="bilinear")

    ds = gdal.Open(tmp_out)
    if ds is None:
        raise RuntimeError("gdal.Translate failed during resize")
    result = ds.GetRasterBand(1).ReadAsArray()
    ds = None

    # Cleanup
    for f in (tmp_in, tmp_out):
        try:
            os.remove(f)
        except OSError:
            pass
    try:
        os.rmdir(tmp_dir)
    except OSError:
        pass

    return result


def dem_to_stl(
    tiff_path,
    input_geojson_or_bounds,
    stl_path,
    z_scale=1.0,
    xy_scale=0.4,
    max_dimension_mm=0,
    base_height=2.0,
    min_height_m=0.0,
    border=0,
    preview=False,
    progress_callback=None,
):
    """
    Convert a DEM GeoTIFF to an STL 3D model.

    Parameters:
        tiff_path (str): Path to the input DEM TIFF file.
        input_geojson_or_bounds (str, Path, or tuple): GeoJSON path for clipping,
            or a tuple of (xmin, xmax, ymin, ymax) for bounding box.
        stl_path (str): Path to save the output STL file.
        z_scale (float): Scale factor for Z (elevation to mm).
        xy_scale (float): mm/pixel for X and Y.
        max_dimension_mm (float): Max dimension in mm. 0 = no resize.
        base_height (float): Base height in mm added to the model.
        min_height_m (float): Minimum elevation in meters. Lower values are clamped.
        border (int): Pixels to add as border around the model.
        preview (bool): If True and pyvista is available, show 3D preview.
        progress_callback (callable, optional): Called with (percent, message).

    Returns:
        dict: Summary info (vertex_count, face_count, z_min, z_max, dimensions_mm).
    """

    def _progress(pct, msg):
        if progress_callback:
            progress_callback(pct, msg)

    tiff_path = str(tiff_path)
    stl_path = str(stl_path)
    src_stem = Path(tiff_path).stem
    src_dir = Path(tiff_path).parent

    # Use temp directory for intermediate files to avoid polluting user's data dir
    tmp_dir = tempfile.mkdtemp(prefix="terrain2stl_")
    reprojected_tiff_path = os.path.join(tmp_dir, f"{src_stem}_reprojected.tif")
    intermediate_tiff_path = os.path.join(tmp_dir, f"{src_stem}_clipped.tif")

    try:
        # Step 1: Reproject to EPSG:3857
        reproject_dem(tiff_path, reprojected_tiff_path, target_crs="EPSG:3857",
                      progress_callback=lambda p, m: _progress(p, m))

        # Step 2: Clip
        if not isinstance(input_geojson_or_bounds, (str, Path)):
            intermediate_tiff_path = clip_dem_to_extent(
                input_tiff=reprojected_tiff_path,
                extent=input_geojson_or_bounds,
                output_tiff=intermediate_tiff_path,
                nodata=min_height_m,
                progress_callback=lambda p, m: _progress(p, m),
            )
        else:
            intermediate_tiff_path = clip_dem_to_geojson(
                input_tiff=reprojected_tiff_path,
                input_geojson=input_geojson_or_bounds,
                output_tiff=intermediate_tiff_path,
                nodata=min_height_m,
                max_dimension_mm=max_dimension_mm,
                resolution=xy_scale,
                progress_callback=lambda p, m: _progress(p, m),
            )

        # Step 3: Read elevation data
        _progress(40, "Reading elevation data...")
        elevation, nodata, geotransform, projection = read_dem_as_array(
            intermediate_tiff_path
        )

        # Handle NoData values
        if nodata is not None:
            elevation[elevation == nodata] = min_height_m

        # Clamp below min_height_m
        elevation[elevation < min_height_m] = min_height_m

        # Step 4: Resize if needed
        if max_dimension_mm > 0:
            _progress(45, "Resizing...")
            src_height, src_width = elevation.shape
            if src_width > src_height:
                new_width = int(max_dimension_mm / xy_scale)
                new_height = max(1, int((src_height / src_width) * new_width))
            else:
                new_height = int(max_dimension_mm / xy_scale)
                new_width = max(1, int((src_width / src_height) * new_height))
            elevation = _resize_array_gdal(elevation, new_width, new_height,
                                           nodata if nodata is not None else min_height_m)

        # Step 5: Add border
        if border > 0:
            _progress(50, "Adding border...")
            elevation = np.pad(
                elevation, pad_width=border, mode="constant",
                constant_values=min_height_m,
            )

        rows, cols = elevation.shape
        _progress(55, f"Grid: {cols} x {rows} ({rows * cols:,} vertices)")

        # Step 6: Scale elevation
        Z_grid = elevation * z_scale
        Z_grid = Z_grid + base_height - min_height_m * z_scale

        # Step 7: Create X and Y grids (Y reversed for bottom-left origin)
        x = np.arange(cols) * xy_scale
        y = np.arange(rows)[::-1] * xy_scale
        X_grid, Y_grid = np.meshgrid(x, y)

        X = X_grid.flatten()
        Y = Y_grid.flatten()
        Z = Z_grid.flatten()
        vertices = np.column_stack((X, Y, Z))

        # Step 8: Generate faces (2 triangles per grid cell)
        vertex_ids = np.arange(rows * cols).reshape((rows, cols))

        v0 = vertex_ids[:-1, :-1].flatten()
        v1 = vertex_ids[:-1, 1:].flatten()
        v2 = vertex_ids[1:, 1:].flatten()
        v3 = vertex_ids[1:, :-1].flatten()

        faces1 = np.column_stack((v0, v2, v1))
        faces2 = np.column_stack((v0, v3, v2))
        faces = np.vstack((faces1, faces2))

        # Step 9: Add base (side walls + bottom)
        sampling_ring = np.concatenate([
            vertex_ids[0],
            vertex_ids[1:, -1],
            vertex_ids[-1, :-1][::-1],
            vertex_ids[1:-1, 0][::-1],
        ])
        base_x = X[sampling_ring]
        base_y = Y[sampling_ring]
        base_vertices = np.column_stack((base_x, base_y, np.zeros_like(base_x)))
        base_vertex_ids = np.arange(len(vertices), len(vertices) + len(base_vertices))
        edge_vertex_ids = vertex_ids.flatten()[sampling_ring]

        side_v0 = edge_vertex_ids
        side_v1 = base_vertex_ids
        side_v2 = np.roll(base_vertex_ids, 1)
        side_v3 = np.roll(edge_vertex_ids, 1)
        side_faces1 = np.column_stack((side_v0, side_v1, side_v2))
        side_faces2 = np.column_stack((side_v0, side_v2, side_v3))
        side_faces = np.vstack((side_faces1, side_faces2))

        # Base triangle fan
        base_center = np.array([[np.mean(base_x), np.mean(base_y), 0]])
        base_center_id = len(vertices) + len(base_vertices)
        base_faces = np.column_stack((
            base_center_id * np.ones(len(base_vertices), dtype=int),
            base_vertex_ids,
            np.roll(base_vertex_ids, -1),
        ))

        vertices = np.vstack((vertices, base_vertices, base_center))
        faces = np.vstack((faces, side_faces, base_faces))

        z_min = float(vertices[:, 2].min())
        z_max = float(vertices[:, 2].max())
        _progress(70, f"Z range: {z_min:.2f} - {z_max:.2f} mm")

        # Step 10: Preview (optional)
        if preview and HAS_PYVISTA:
            _progress(75, "Opening 3D preview...")
            pv.PolyData(
                vertices,
                np.column_stack((np.ones_like(faces[:, 0]) * 3, faces)),
            ).plot()

        # Step 11: Write STL
        _progress(80, "Generating STL mesh...")
        stl_mesh = _write_stl(vertices, faces, stl_path)

        _progress(100, f"Saved to {stl_path}")

        width_mm = float(vertices[:, 0].max() - vertices[:, 0].min())
        depth_mm = float(vertices[:, 1].max() - vertices[:, 1].min())

        return {
            "vertex_count": len(vertices),
            "face_count": len(faces),
            "z_min_mm": z_min,
            "z_max_mm": z_max,
            "width_mm": width_mm,
            "depth_mm": depth_mm,
            "height_mm": z_max,
            "stl_path": stl_path,
        }

    finally:
        # Cleanup temp files
        import shutil
        shutil.rmtree(tmp_dir, ignore_errors=True)


def _write_stl(vertices, faces, stl_path):
    """Write vertices/faces to an STL file. Uses pyvista if available, else manual binary STL."""
    if HAS_PYVISTA:
        mesh = pv.PolyData(
            vertices,
            np.column_stack((np.ones_like(faces[:, 0]) * 3, faces)),
        )
        mesh.save(stl_path)
        return mesh

    # Manual binary STL writer (fallback when pyvista is not available)
    import struct

    def _normal(v0, v1, v2):
        a = vertices[v1] - vertices[v0]
        b = vertices[v2] - vertices[v0]
        n = np.cross(a, b)
        length = np.linalg.norm(n)
        if length > 0:
            n = n / length
        return n

    with open(stl_path, "wb") as f:
        # Header (80 bytes)
        header = b"Terrain to STL - QGIS Plugin".ljust(80, b" ")
        f.write(header)
        # Number of triangles
        f.write(struct.pack("<I", len(faces)))

        for face in faces:
            v0, v1, v2 = vertices[face[0]], vertices[face[1]], vertices[face[2]]
            n = _normal(face[0], face[1], face[2])
            f.write(struct.pack("<3f", *n))
            f.write(struct.pack("<3f", *v0))
            f.write(struct.pack("<3f", *v1))
            f.write(struct.pack("<3f", *v2))
            f.write(struct.pack("<H", 0))  # attribute byte count

    return None
