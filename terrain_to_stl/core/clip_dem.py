"""
Core DEM processing utilities for the Terrain to STL QGIS plugin.
Uses GDAL/OGR (bundled with QGIS) for all raster operations.
"""

from osgeo import gdal, ogr, osr
from pathlib import Path
import os


def _resize_raster(tiff_path, xmin, xmax, ymin, ymax,
                   max_dimension_mm, resolution, progress_callback=None):
    """
    Resize a GeoTIFF so its longest side fits within max_dimension_mm.

    Dimensions are computed from the geographic extent and target resolution.
    The max(1, ...) guard prevents zero-sized dimensions with extreme aspect ratios.

    Parameters:
        tiff_path (str): Path to the GeoTIFF to resize (modified in place).
        xmin, xmax, ymin, ymax (float): Geographic extent of the raster.
        max_dimension_mm (float): Target maximum dimension in mm.
        resolution (float): Target resolution in mm/pixel.
        progress_callback (callable, optional): Called with (percent, message).
    """
    if progress_callback:
        progress_callback(28, "Resizing...")

    if xmax - xmin > ymax - ymin:
        new_width = int(max_dimension_mm / resolution)
        new_height = max(1, int((ymax - ymin) / (xmax - xmin) * new_width))
    else:
        new_height = int(max_dimension_mm / resolution)
        new_width = max(1, int((xmax - xmin) / (ymax - ymin) * new_height))

    resized_tiff = Path(tiff_path).with_suffix(".resized.tif")
    options = gdal.WarpOptions(width=new_width, height=new_height,
                               resampleAlg="bilinear")
    result = gdal.Warp(str(resized_tiff), str(tiff_path), options=options)
    if result is None:
        raise RuntimeError("Resize warp failed")
    result = None
    os.replace(resized_tiff, tiff_path)


def reproject_dem(input_tiff, output_tiff, target_crs="EPSG:3857", src_crs=None,
                  progress_callback=None):
    """
    Reproject a DEM GeoTIFF to a target coordinate reference system (CRS).

    Parameters:
        input_tiff (str): Path to the input DEM TIFF file.
        output_tiff (str): Path to save the reprojected GeoTIFF file.
        target_crs (str): Target CRS in EPSG code format. Default is 'EPSG:3857'.
        src_crs (str, optional): Source CRS. If None, read from file.
        progress_callback (callable, optional): Called with (percent, message).

    Returns:
        str: Path to the reprojected GeoTIFF file.
    """
    if progress_callback:
        progress_callback(5, f"Reprojecting to {target_crs}...")

    if src_crs is None:
        src_ds = gdal.Open(input_tiff)
        if src_ds is not None:
            if src_ds.GetSpatialRef() is None:
                src_crs = "EPSG:4326"
            # otherwise, CRS will be read from input_tiff when warped
            src_ds = None

    warp_kwargs = dict(
        dstSRS=target_crs,
        resampleAlg="bilinear",
        creationOptions=["COMPRESS=DEFLATE", "PREDICTOR=2"],
    )
    if src_crs is not None:
        warp_kwargs["srcSRS"] = src_crs

    result = gdal.Warp(output_tiff, input_tiff, **warp_kwargs)
    if result is None:
        raise RuntimeError(f"gdal.Warp failed for {input_tiff}")
    result = None

    if progress_callback:
        progress_callback(15, "Reprojection complete.")

    return output_tiff


def clip_dem_to_extent(input_tiff, extent, output_tiff=None, nodata=0,
                       max_dimension_mm=0, resolution=0.4,
                       progress_callback=None):
    """
    Clip a DEM GeoTIFF using a bounding box extent and resize it so the longer
    side is int(max_dimension_mm / resolution) pixels.
    While the resize could be separate, it is done here in order to have a drop-in
    replacement for `clip_dem_to_geojson`.

    Parameters:
        input_tiff (str): Path to the input DEM TIFF file.
        extent (tuple): Bounding box as (xmin, xmax, ymin, ymax).
        output_tiff (str, optional): Output path. Default: same dir as input.
        nodata (float): NoData value for output. Default is 0.
        max_dimension_mm (float): Max dimension in mm. 0 = no resize.
        resolution (float): mm/pixel. Default 0.4.
        progress_callback (callable, optional): Called with (percent, message).

    Returns:
        str: Path to the clipped GeoTIFF file.
    """
    if progress_callback:
        progress_callback(20, "Clipping to extent...")

    if output_tiff is None:
        output_tiff = Path(input_tiff).parent / f"{Path(input_tiff).stem}_clipped.tif"

    xmin, xmax, ymin, ymax = extent
    result = gdal.Translate(
        output_tiff,
        input_tiff,
        projWin=[xmin, ymax, xmax, ymin],
        creationOptions=["COMPRESS=DEFLATE", "PREDICTOR=2"],
    )
    if result is None:
        raise RuntimeError(f"gdal.Translate failed for extent {extent}")
    result = None

    # Resize if max_dimension_mm is set
    if max_dimension_mm > 0:
        _resize_raster(output_tiff, xmin, xmax, ymin, ymax,
                       max_dimension_mm, resolution, progress_callback)

    if progress_callback:
        progress_callback(30, "Extent clip complete.")

    return str(output_tiff)


def clip_dem_to_geojson(
    input_tiff,
    input_geojson,
    output_tiff=None,
    nodata=0,
    max_dimension_mm=160,
    resolution=0.4,
    progress_callback=None,
):
    """
    Clip a DEM GeoTIFF using a GeoJSON file or extent tuple after resizing
    so the longer size is int(max_dimension_mm / resolution) pixels. The
    resize is done before clipping in order to reduce pixelization of the boundary.

    Parameters:
        input_tiff (str): Path to the input DEM TIFF file.
        input_geojson (str or tuple): GeoJSON path or (xmin, xmax, ymin, ymax).
        output_tiff (str, optional): Output path.
        nodata (float): NoData value. Default is 0.
        max_dimension_mm (float): Max dimension in mm. Default 160.
        resolution (float): mm/pixel. Default 0.4.
        progress_callback (callable, optional): Called with (percent, message).

    Returns:
        str: Path to the clipped GeoTIFF file.
    """
    if progress_callback:
        progress_callback(20, "Clipping DEM...")

    if output_tiff is None:
        output_tiff = Path(input_tiff).parent / f"{Path(input_tiff).stem}_clipped.tif"

    if isinstance(input_geojson, (str, Path)):
        input_geojson = str(input_geojson)
        driver = ogr.GetDriverByName("GeoJSON")
        datasource = driver.Open(input_geojson, 0)
        layer = datasource.GetLayer()
        xmin, xmax, ymin, ymax = layer.GetExtent()
        srs = layer.GetSpatialRef()
        if srs is not None and srs.GetAuthorityCode(None):
            bounds_srs = f"EPSG:{srs.GetAuthorityCode(None)}"
        else:
            bounds_srs = "EPSG:4326"
        datasource = None
    else:
        xmin, xmax, ymin, ymax = input_geojson
        bounds_srs = "EPSG:4326"

    # Step 1: Warp to bounds
    result = gdal.Warp(
        output_tiff,
        input_tiff,
        format="GTiff",
        outputBounds=[xmin, ymin, xmax, ymax],
        outputBoundsSRS=bounds_srs,
        dstSRS="EPSG:3857",
        resampleAlg="bilinear",
    )
    if result is None:
        raise RuntimeError(f"gdal.Warp failed to create {output_tiff}")
    result = None

    if not Path(output_tiff).exists():
        raise RuntimeError(f"gdal.Warp failed to create {output_tiff}")

    if progress_callback:
        progress_callback(25, "Bounds warp complete.")

    # Step 2: Resize if max_dimension_mm is set
    if max_dimension_mm > 0:
        _resize_raster(output_tiff, xmin, xmax, ymin, ymax,
                       max_dimension_mm, resolution, progress_callback)

    # Step 3: Crop to cutline if GeoJSON was provided
    if isinstance(input_geojson, str):
        if progress_callback:
            progress_callback(32, "Cropping to cutline...")

        cropped_tiff = Path(output_tiff).with_suffix(".cropped.tif")
        options = gdal.WarpOptions(
            cutlineDSName=input_geojson,
            cropToCutline=True,
            dstNodata=nodata,
            dstSRS="EPSG:3857",
            resampleAlg="bilinear",
        )
        result = gdal.Warp(str(cropped_tiff), str(output_tiff), options=options)
        if result is None:
            raise RuntimeError("Cutline crop failed")
        result = None
        os.replace(cropped_tiff, output_tiff)

    if progress_callback:
        progress_callback(35, "Clipping complete.")

    return str(output_tiff)


def read_dem_as_array(tiff_path):
    """
    Read a DEM GeoTIFF into a numpy array using GDAL.

    Returns:
        tuple: (elevation_array, nodata_value, geotransform, projection_wkt)
    """
    ds = gdal.Open(tiff_path)
    if ds is None:
        raise RuntimeError(f"Could not open {tiff_path}")

    band = ds.GetRasterBand(1)
    elevation = band.ReadAsArray()
    nodata = band.GetNoDataValue()
    geotransform = ds.GetGeoTransform()
    projection = ds.GetProjection()

    ds = None
    return elevation, nodata, geotransform, projection
