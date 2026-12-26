from pathlib import Path

import rasterio
import numpy as np
import os
import matplotlib.pyplot as plt
from argparse import ArgumentParser
from PIL import Image
import pyvista as pv

from core.clip_dem import clip_dem_to_geojson, clip_dem_to_extent, reproject_dem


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
):
    """
    Convert a DEM GeoTIFF to an STL 3D model by cropping it to a specific area.
    
    **To use**: download a DEM GeoTIFF from a source like USGS Earth Explorer and a
    GeoJSON file that defines the area you want to crop. Then run this script 
    with the paths to those files and the desired output STL file.

    Parameters:
        tiff_path (str): Path to the input DEM TIFF file.
        input_geojson_or_bounds (str or tuple): Path to the input GeoJSON file for clipping, or a tuple of (xmin, xmax, ymin, ymax) for the bounding box.
        stl_path (str): Path to save the output STL file.
        z_scale (float): scale factor for Z that converts elevation units to
                         millimeters. Use this to exaggerate or reduce vertical relief.
        xy_scale (float): mm/pixel for X and Y. Use this to scale the horizontal
                          dimensions of the model. Default is 0.4 mm/pixel, which is suitable 
                          for most 3D printers.
        max_dimension_mm (float): Maximum dimension of the output model in millimeters.
                                  If greater than 0, the model will be resized to fit within
                                  this dimension while maintaining aspect ratio.
        base_height (float): Height of the base in mm that will be added to the model.
        min_height_m (float): Minimum height in the model, in meters. Any elevation
                              below this will be set to this value. Useful for removing
                              ocean or void areas.
        border (int): Number of pixels to add as a border around the model.
        preview (bool): If True, display a 3D preview of the model using PyVista.
    """
    
    # first, reproject to EPSG:3857 (Web Mercator) to ensure consistent units and projection
    reprojected_tiff_path = Path(tiff_path).parent / f"{Path(tiff_path).stem}_reprojected.tif"
    reproject_dem(tiff_path, reprojected_tiff_path, target_crs='EPSG:3857')
    
    intermediate_tiff_path = Path(tiff_path).parent / f"{Path(tiff_path).stem}_clipped.tif"
    if not isinstance(input_geojson_or_bounds, str) and not isinstance(input_geojson_or_bounds, Path):
        intermediate_tiff_path = clip_dem_to_extent(
            input_tiff=reprojected_tiff_path,
            extent=input_geojson_or_bounds,
            output_tiff=intermediate_tiff_path,
            nodata=min_height_m,
        )
    else:
        intermediate_tiff_path = clip_dem_to_geojson(
            input_tiff=reprojected_tiff_path,
            input_geojson=input_geojson_or_bounds,
            output_tiff=intermediate_tiff_path,
            nodata=min_height_m,
            max_dimension_mm=max_dimension_mm,
            resolution=xy_scale,
        )
    
    print(f"Reading {intermediate_tiff_path}...")
    with rasterio.open(intermediate_tiff_path) as src:
        print("Bounds:", src.bounds)
        print(f"Left: {src.bounds.left}, Bottom: {src.bounds.bottom}")
        print(f"Right: {src.bounds.right}, Top: {src.bounds.top}")

        # Check the Coordinate Reference System (e.g., EPSG:4326)
        print("CRS:", src.crs)
        elevation = src.read(1)
        nodata = src.nodata

    # Handle NoData values (e.g., oceans or voids)
    if nodata is not None:
        elevation[elevation == nodata] = min_height_m

    # Set base height for the model
    elevation[elevation < min_height_m] = min_height_m

    # resize image
    if max_dimension_mm > 0:
        # Calculate the new dimensions based on the maximum dimension
        src_width = elevation.shape[1]
        src_height = elevation.shape[0]
        if src_width > src_height:
            new_width = int(max_dimension_mm / xy_scale)
            new_height = int((src_height / src_width) * new_width)
        else:
            new_height = int(max_dimension_mm / xy_scale)
            new_width = int((src_width / src_height) * new_height)
        # Resize the image
        elevation = Image.fromarray(elevation).resize((new_width, new_height), Image.BILINEAR)
        elevation = np.array(elevation)

    # add border if specified
    if border > 0:
        elevation = np.pad(
            elevation, pad_width=border, mode="constant", constant_values=min_height_m
        )

    rows, cols = elevation.shape
    print(f"Grid size after subsampling: {cols} x {rows} ({rows*cols:,} vertices)")

    # Scale elevation
    Z_grid = elevation * z_scale
    Z_grid = Z_grid + base_height - min_height_m * z_scale

    # Create X and Y grids
    # Note: We reverse the Y array so the origin is at the bottom-left corner, which is standard for 3D printing.
    x = np.arange(cols) * xy_scale
    y = np.arange(rows)[::-1] * xy_scale
    X_grid, Y_grid = np.meshgrid(x, y)

    # Flatten arrays for vertex creation
    X = X_grid.flatten()
    Y = Y_grid.flatten()
    Z = Z_grid.flatten()
    vertices = np.column_stack((X, Y, Z))

    # Generate Faces (Triangles)
    # Every grid cell is split into 2 triangles
    n_faces = 2 * (rows - 1) * (cols - 1)

    # Create a grid of vertex indices
    vertex_ids = np.arange(rows * cols).reshape((rows, cols))

    # Get the 4 corners of each cell
    v0 = vertex_ids[:-1, :-1].flatten()  # bottom-left
    v1 = vertex_ids[:-1, 1:].flatten()  # bottom-right
    v2 = vertex_ids[1:, 1:].flatten()  # top-right
    v3 = vertex_ids[1:, :-1].flatten()  # top-left

    # Define the two triangles for each cell
    faces1 = np.column_stack((v0, v2, v1))
    faces2 = np.column_stack((v0, v3, v2))
    faces = np.vstack((faces1, faces2))

    # Add base to the model
    # Base vertices are all edge vertices; this is needed to close edges
    sampling_ring = np.concatenate(
        [
            vertex_ids[0],
            vertex_ids[1:, -1],
            vertex_ids[-1, :-1][::-1],
            vertex_ids[1:-1, 0][::-1],
        ]
    )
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

    # triangles for the base, keeping all edges closed
    # Create a triangle fan for the base
    base_center = np.array([[np.mean(base_x), np.mean(base_y), 0]])
    base_center_id = len(vertices) + len(base_vertices)
    base_faces = np.column_stack(
        (
            base_center_id * np.ones(len(base_vertices), dtype=int),
            base_vertex_ids,
            np.roll(base_vertex_ids, -1),
        )
    )

    vertices = np.vstack((vertices, base_vertices, base_center))
    faces = np.vstack((faces, side_faces, base_faces))

    print(f"Z min: {vertices[:, 2].min()}, Z max: {vertices[:, 2].max()}")
    if preview:
        pv.PolyData(
            vertices, np.column_stack((np.ones_like(faces[:, 0]) * 3, faces))
        ).plot()

    # Create the STL mesh
    print("Generating 3D mesh...")
    stl_mesh = pv.PolyData(vertices, np.column_stack((np.ones_like(faces[:, 0]) * 3, faces)))
    print(f"Mesh has {stl_mesh.n_points:,} vertices and {stl_mesh.n_faces:,} faces.")
    # Save to STL
    print(f"Saving to {stl_path}...")
    stl_mesh.save(stl_path)
    print("Conversion complete!")


# ==========================================
# Example Usage
# ==========================================
if __name__ == "__main__":
    parser = ArgumentParser(description="Convert a DEM GeoTIFF to an STL 3D model.")
    parser.add_argument("input_tiff", help="Path to the input DEM TIFF file.")
    parser.add_argument("input_geojson", help="Path to the input GeoJSON file for clipping.")
    parser.add_argument(
        "output_stl", help="Path to save the output STL file."
    )
    parser.add_argument(
        "--z_scale",
        "-z",
        type=float,
        default=0.006,
        help="Scale factor for Z (elevation) in mm. Default is 0.006.",
    )
    parser.add_argument(
        "--xy_scale",
        "-xy",
        type=float,
        default=0.4,
        help="Scale factor for X and Y in mm/pixel. Default is 0.4. Should be at least your nozzle diameter.",
    )
    parser.add_argument(
        "--max_dimension_mm",
        "-s",
        type=int,
        default=0,
        help="Maximum dimension of the output model in millimeters. If 0, no resizing will be performed.",
    )
    parser.add_argument(
        "--base_height",
        "-b",
        type=float,
        default=2.0,
        help="Height of the base in mm. Default is 2.0.",
    )
    parser.add_argument(
        "--min_height_m",
        "-m",
        type=float,
        default=-50.0,
        help="Minimum height in meters. Default is -50.0.",
    )
    parser.add_argument(
        "--border",
        "-br",
        type=int,
        default=20,
        help="Number of pixels to add as a border. Default is 20.",
    )
    parser.add_argument(
        "--preview",
        "-p",
        action="store_true",
        help="If set, display a 3D preview of the model.",
    )

    args = parser.parse_args()

    # Check if file exists to prevent crashes during testing
    if os.path.exists(args.input_tiff):
        dem_to_stl(
            tiff_path=args.input_tiff,
            input_geojson_or_bounds=args.input_geojson,
            stl_path=args.output_stl,
            z_scale=args.z_scale,
            xy_scale=args.xy_scale,
            max_dimension_mm=args.max_dimension_mm,
            base_height=args.base_height,
            min_height_m=args.min_height_m,
            border=args.border,
            preview=args.preview,
        )
    else:
        print(f"Error: {args.input_tiff} not found. Please update the input_tiff variable.")
