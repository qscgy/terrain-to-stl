from osgeo import gdal, ogr
from pathlib import Path
from argparse import ArgumentParser
import os
import rasterio


def reproject_dem(input_tiff, output_tiff, target_crs="EPSG:3857", src_crs=None):
    """
    Reproject a DEM GeoTIFF to a target coordinate reference system (CRS).

    Parameters:
        input_tiff (str): Path to the input DEM TIFF file.
        output_tiff (str): Path to save the reprojected GeoTIFF file.
        target_crs (str): Target CRS in EPSG code format. Default is 'EPSG:3857' (Web Mercator).
        src_crs (str, optional): Source CRS in EPSG code format. If None, it is read from
                                 the file; if the file has no CRS metadata, EPSG:4326
                                 (WGS 84 longitude/latitude) is assumed.

    Returns:
        str: Path to the reprojected GeoTIFF file.
    """
    if src_crs is None:
        src_ds = gdal.Open(input_tiff)
        if src_ds is not None:
            if src_ds.GetSpatialRef() is None:
                print(
                    f"Warning: {input_tiff} has no CRS metadata; assuming EPSG:4326 "
                    "(WGS 84 longitude/latitude). Pass src_crs=... if that is wrong."
                )
                src_crs = "EPSG:4326"
            src_ds = None

    warp_kwargs = dict(
        dstSRS=target_crs,
        creationOptions=["COMPRESS=DEFLATE", "PREDICTOR=2"],
    )
    if src_crs is not None:
        warp_kwargs["srcSRS"] = src_crs

    gdal.Warp(output_tiff, input_tiff, **warp_kwargs)
    return output_tiff


def clip_dem_to_extent(input_tiff, extent, output_tiff=None, nodata=0):
    """
    Clip a DEM GeoTIFF using a bounding box extent.

    Parameters:
        input_tiff (str): Path to the input DEM TIFF file.
        extent (tuple): Bounding box as (xmin, xmax, ymin, ymax).
        output_tiff (str, optional): Path to save the clipped GeoTIFF file. If None,
                                     a default name will be used in the same directory
                                     as `input_tiff`.
        nodata (float): Value to use for NoData pixels in the output. Default is 0.

    Returns:
        str: Path to the clipped GeoTIFF file.
    """
    if output_tiff is None:
        output_tiff = Path(input_tiff).parent / f"{Path(input_tiff).stem}_clipped.tif"

    xmin, xmax, ymin, ymax = extent
    gdal.Translate(
        output_tiff,
        input_tiff,
        projWin=[xmin, ymax, xmax, ymin],
        creationOptions=["COMPRESS=DEFLATE", "PREDICTOR=2"],
    )

    return output_tiff


def clip_dem_to_geojson(
    input_tiff,
    input_geojson,
    output_tiff=None,
    nodata=0,
    max_dimension_mm=160,
    resolution=0.4,
):
    """
    Clip a DEM GeoTIFF using a GeoJSON file.

    Parameters:
        input_tiff (str): Path to the input DEM TIFF file.
        input_geojson (str): Path to the input GeoJSON file for clipping.
        output_tiff (str, optional): Path to save the clipped GeoTIFF file. If None,
                                     a default name will be used in the same directory
                                     as `input_tiff`.
        nodata (float): Value to use for NoData pixels in the output. Default is 0.
        max_dimension_mm (float): Maximum dimension of the output image in millimeters.
                                  Default is 160.
        resolution (float): Resolution of the output image in mm/pixel. Default is 0.4.
                            Should be your nozzle width or larger.

    Returns:
        str: Path to the clipped GeoTIFF file.
    """
    if output_tiff is None:
        output_tiff = Path(input_tiff).parent / f"{Path(input_tiff).stem}_clipped.tif"

    if isinstance(input_geojson, str) or isinstance(input_geojson, Path):
        input_geojson = str(input_geojson)
        driver = ogr.GetDriverByName("GeoJSON")
        datasource = driver.Open(input_geojson, 0)
        layer = datasource.GetLayer()
        xmin, xmax, ymin, ymax = layer.GetExtent()
        srs = layer.GetSpatialRef()
        if srs is not None and srs.GetAuthorityCode(None):
            # The GeoJSON's own CRS, e.g. "urn:ogc:def:crs:EPSG::3857" -> EPSG:3857
            bounds_srs = f"EPSG:{srs.GetAuthorityCode(None)}"
        else:
            bounds_srs = "EPSG:4326"  # RFC 7946 default when no crs member is present
    else:
        xmin, xmax, ymin, ymax = input_geojson
        bounds_srs = "EPSG:4326"

    gdal.Warp(
        output_tiff,
        input_tiff,
        format="GTiff",
        outputBounds=[xmin, ymin, xmax, ymax],
        outputBoundsSRS=bounds_srs,
        dstSRS="EPSG:3857",  # Keeps the output matched to Web Mercator grid lines
        resampleAlg="bilinear",  # Best resampling method for elevation profiles
    )
    if not Path(output_tiff).exists():
        raise RuntimeError(
            f"gdal.Warp failed to create {output_tiff} (see GDAL error messages above)"
        )

    if max_dimension_mm > 0:
        if xmax - xmin > ymax - ymin:
            new_width = int(max_dimension_mm / resolution)
            new_height = int((ymax - ymin) / (xmax - xmin) * new_width)
        else:
            new_height = int(max_dimension_mm / resolution)
            new_width = int((xmax - xmin) / (ymax - ymin) * new_height)

        resized_tiff = Path(output_tiff).with_suffix(".resized.tif")
        options = gdal.WarpOptions(
            width=new_width,
            height=new_height,
        )
        print(output_tiff)
        gdal.Warp(
            str(resized_tiff),
            str(output_tiff),
            options=options,
        )
        os.replace(resized_tiff, output_tiff)

    cropped_tiff = Path(output_tiff).with_suffix(".cropped.tif")
    options = gdal.WarpOptions(
        cutlineDSName=input_geojson,
        cropToCutline=True,
        dstNodata=nodata,
        dstSRS="EPSG:3857",
        resampleAlg="bilinear",
    )
    gdal.Warp(
        str(cropped_tiff),
        str(output_tiff),
        options=options,
    )
    os.replace(cropped_tiff, output_tiff)

    return output_tiff


if __name__ == "__main__":
    parser = ArgumentParser(description="Clip a DEM GeoTIFF using a GeoJSON file.")
    parser.add_argument("input_tiff", help="Path to the input DEM TIFF file.")
    parser.add_argument(
        "input_geojson", help="Path to the input GeoJSON file for clipping."
    )
    parser.add_argument(
        "--output",
        "-o",
        help="Path to save the clipped GeoTIFF file. If not provided, a default name will be used.",
        default=None,
    )
    parser.add_argument(
        "--nodata",
        "-n",
        type=float,
        help="Value to use for NoData pixels in the output. Default is 0.",
        default=0,
    )

    args = parser.parse_args()

    clipped_tiff_path = clip_dem_to_geojson(
        args.input_tiff, args.input_geojson, args.output, args.nodata
    )
    print(f"Clipped DEM saved to: {clipped_tiff_path}")
