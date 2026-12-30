"""
Dialog for Terrain to STL plugin. Built programmatically (no .ui file needed).
"""

import os
from pathlib import Path

from qgis.PyQt.QtCore import pyqtSignal, Qt, QPoint
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QGroupBox,
    QLabel, QComboBox, QDoubleSpinBox, QSpinBox, QLineEdit,
    QPushButton, QFileDialog, QRadioButton, QButtonGroup,
    QDialogButtonBox, QCheckBox
)
from qgis.core import (
    QgsProject, QgsRasterLayer, QgsVectorLayer, QgsCoordinateReferenceSystem,
    QgsRectangle, QgsCoordinateTransform, QgsPointXY, QgsWkbTypes,
    QgsVectorFileWriter, Qgis, QgsGeometry
)
from qgis.gui import QgsMapToolEmitPoint, QgsRubberBand

import tempfile


class ExtentMapTool(QgsMapToolEmitPoint):
    """Map tool for drawing a bounding box on the canvas."""

    extent_drawn = pyqtSignal(object)  # QgsRectangle

    def __init__(self, canvas):
        super().__init__(canvas)
        self.canvas = canvas
        self.rubber_band = QgsRubberBand(canvas, QgsWkbTypes.PolygonGeometry)
        self.rubber_band.setColor(QColor(255, 0, 0, 100))
        self.rubber_band.setWidth(2)
        self.start_point = None

    def canvasPressEvent(self, event):
        self.start_point = self.toMapCoordinates(event.pos())
        self.rubber_band.reset()

    def canvasMoveEvent(self, event):
        if self.start_point is None:
            return
        end_point = self.toMapCoordinates(event.pos())
        self._update_rect(self.start_point, end_point)

    def canvasReleaseEvent(self, event):
        if self.start_point is None:
            return
        end_point = self.toMapCoordinates(event.pos())
        rect = QgsRectangle(self.start_point, end_point)
        self.extent_drawn.emit(rect)
        self.start_point = None
        self.rubber_band.reset()

    def _update_rect(self, start, end):
        self.rubber_band.reset()
        points = [
            QgsPointXY(start.x(), start.y()),
            QgsPointXY(end.x(), start.y()),
            QgsPointXY(end.x(), end.y()),
            QgsPointXY(start.x(), end.y()),
            QgsPointXY(start.x(), start.y()),
        ]
        geom = QgsGeometry.fromPolygonXY([points])
        self.rubber_band.addGeometry(geom, doUpdate=True)

    def deactivate(self):
        self.rubber_band.reset()
        super().deactivate()


class TerrainToStlDialog(QDialog):
    """Main dialog for the Terrain to STL plugin."""

    export_requested = pyqtSignal(dict)

    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.setWindowTitle("Terrain to STL")
        self.setMinimumWidth(500)
        self._map_tool = None
        self._drawn_extent = None
        self._setup_ui()

    def _setup_ui(self):
        layout = QVBoxLayout(self)

        # --- Raster layer selection ---
        raster_group = QGroupBox("Input DEM")
        raster_layout = QFormLayout(raster_group)

        self.raster_combo = QComboBox()
        self.raster_combo.setMinimumWidth(300)
        raster_layout.addRow("DEM Layer:", self.raster_combo)

        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(self.populate_raster_layers)
        raster_layout.addRow("", refresh_btn)

        layout.addWidget(raster_group)

        # --- Extent selection ---
        extent_group = QGroupBox("Clip Extent")
        extent_layout = QVBoxLayout(extent_group)

        self.extent_button_group = QButtonGroup(self)

        self.radio_canvas = QRadioButton("Use current canvas extent")
        self.radio_canvas.setChecked(True)
        self.extent_button_group.addButton(self.radio_canvas)
        extent_layout.addWidget(self.radio_canvas)

        self.radio_layer = QRadioButton("Use full raster layer extent")
        self.extent_button_group.addButton(self.radio_layer)
        extent_layout.addWidget(self.radio_layer)

        self.radio_draw = QRadioButton("Draw rectangle on map")
        self.extent_button_group.addButton(self.radio_draw)
        extent_layout.addWidget(self.radio_draw)

        draw_row = QHBoxLayout()
        self.draw_btn = QPushButton("Draw on Map")
        self.draw_btn.setEnabled(False)
        self.draw_btn.clicked.connect(self._start_draw)
        draw_row.addWidget(self.draw_btn)
        self.draw_label = QLabel("No rectangle drawn yet")
        draw_row.addWidget(self.draw_label)
        draw_row.addStretch()
        extent_layout.addLayout(draw_row)

        self.radio_draw.toggled.connect(lambda checked: self.draw_btn.setEnabled(checked))

        self.radio_mask = QRadioButton("Mask to vector polygon layer")
        self.extent_button_group.addButton(self.radio_mask)
        extent_layout.addWidget(self.radio_mask)

        mask_row = QHBoxLayout()
        self.vector_combo = QComboBox()
        self.vector_combo.setMinimumWidth(250)
        self.vector_combo.setEnabled(False)
        mask_row.addWidget(QLabel("Polygon layer:"))
        mask_row.addWidget(self.vector_combo)
        mask_row.addStretch()
        extent_layout.addLayout(mask_row)

        self.radio_mask.toggled.connect(lambda checked: self.vector_combo.setEnabled(checked))

        layout.addWidget(extent_group)

        # --- Output ---
        output_group = QGroupBox("Output")
        output_layout = QFormLayout(output_group)

        output_row = QHBoxLayout()
        self.output_path = QLineEdit()
        self.output_path.setPlaceholderText("Choose output STL path...")
        output_row.addWidget(self.output_path)
        browse_btn = QPushButton("Browse...")
        browse_btn.clicked.connect(self._browse_output)
        output_row.addWidget(browse_btn)
        output_layout.addRow("STL File:", output_row)
        
        self.preview_check = QCheckBox("Show 3D preview (if pyvista is installed)")
        self.preview_check.setChecked(False)
        output_layout.addRow("", self.preview_check)

        layout.addWidget(output_group)

        # --- Parameters ---
        params_group = QGroupBox("Model Parameters")
        params_layout = QFormLayout(params_group)

        self.z_scale = QDoubleSpinBox()
        self.z_scale.setRange(0.0001, 1.0)
        self.z_scale.setSingleStep(0.001)
        self.z_scale.setDecimals(4)
        self.z_scale.setValue(0.006)
        self.z_scale.setToolTip("Vertical scale: converts elevation meters to mm")
        params_layout.addRow("Z Scale (mm/m):", self.z_scale)

        self.xy_scale = QDoubleSpinBox()
        self.xy_scale.setRange(0.01, 10.0)
        self.xy_scale.setSingleStep(0.1)
        self.xy_scale.setDecimals(2)
        self.xy_scale.setValue(0.4)
        self.xy_scale.setToolTip("Horizontal resolution in mm/pixel (>= nozzle diameter)")
        params_layout.addRow("XY Scale (mm/px):", self.xy_scale)

        self.max_dim = QSpinBox()
        self.max_dim.setRange(0, 10000)
        self.max_dim.setValue(160)
        self.max_dim.setSpecialValueText("No limit")
        self.max_dim.setToolTip("Maximum dimension in mm (0 = no resize)")
        params_layout.addRow("Max Dimension (mm):", self.max_dim)

        self.base_height = QDoubleSpinBox()
        self.base_height.setRange(0.0, 50.0)
        self.base_height.setSingleStep(0.5)
        self.base_height.setValue(2.0)
        params_layout.addRow("Base Height (mm):", self.base_height)

        self.min_height = QDoubleSpinBox()
        self.min_height.setRange(-500.0, 9000.0)
        self.min_height.setValue(-50.0)
        self.min_height.setToolTip("Clamp elevations below this value (e.g. -50 to flatten oceans)")
        params_layout.addRow("Min Height (m):", self.min_height)

        self.border = QSpinBox()
        self.border.setRange(0, 500)
        self.border.setValue(20)
        params_layout.addRow("Border (pixels):", self.border)

        layout.addWidget(params_group)

        # --- Buttons ---
        button_box = QDialogButtonBox()
        self.export_btn = button_box.addButton("Export STL", QDialogButtonBox.ButtonRole.AcceptRole)
        button_box.addButton(QDialogButtonBox.StandardButton.Cancel)
        button_box.accepted.connect(self._on_export)
        button_box.rejected.connect(self.reject)
        layout.addWidget(button_box)

    def populate_raster_layers(self):
        """Fill the raster and vector combo boxes with current project layers."""
        self.raster_combo.clear()
        self.vector_combo.clear()

        layers = QgsProject.instance().mapLayers()
        for layer_id, layer in layers.items():
            if isinstance(layer, QgsRasterLayer):
                self.raster_combo.addItem(layer.name(), layer_id)
            elif isinstance(layer, QgsVectorLayer):
                # Only include polygon layers
                if layer.geometryType() == QgsWkbTypes.PolygonGeometry:
                    self.vector_combo.addItem(layer.name(), layer_id)

        if self.raster_combo.count() == 0:
            self.raster_combo.addItem("(no raster layers in project)", None)
        if self.vector_combo.count() == 0:
            self.vector_combo.addItem("(no polygon layers in project)", None)

    def _export_vector_to_geojson(self, layer):
        """Export a vector layer to a temp GeoJSON file for use as a cutline.

        Returns (geojson_path, temp_dir) — caller is responsible for cleanup.
        """
        tmp_dir = tempfile.mkdtemp(prefix="terrain2stl_mask_")
        geojson_path = os.path.join(tmp_dir, "mask.geojson")

        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName = "GeoJSON"
        options.fileEncoding = "UTF-8"

        result = QgsVectorFileWriter.writeAsVectorFormatV3(
            layer,
            geojson_path,
            QgsProject.instance().transformContext(),
            options,
        )
        if result[0] != QgsVectorFileWriter.NoError:
            import shutil
            shutil.rmtree(tmp_dir, ignore_errors=True)
            raise RuntimeError(f"Failed to export vector layer: {result[1]}")

        return geojson_path, tmp_dir

    def _browse_output(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save STL As", "", "STL Files (*.stl);;All Files (*)"
        )
        if path:
            if not path.lower().endswith(".stl"):
                path += ".stl"
            self.output_path.setText(path)

    def _start_draw(self):
        """Activate the map tool for drawing a bounding box."""
        canvas = self.iface.mapCanvas()
        self._map_tool = ExtentMapTool(canvas)
        self._map_tool.extent_drawn.connect(self._on_extent_drawn)
        canvas.setMapTool(self._map_tool)
        self.hide()
        self.iface.messageBar().pushMessage(
            "Terrain to STL",
            "Click and drag on the map to draw a rectangle.",
            level=Qgis.MessageLevel.Info, duration=5,
        )

    def _on_extent_drawn(self, rect):
        self._drawn_extent = rect
        self.draw_label.setText(
            f"Drawn: {rect.width():.0f} x {rect.height():.0f} map units"
        )
        self.iface.mapCanvas().unsetMapTool(self._map_tool)
        self._map_tool = None
        self.show()

    def _to_3857(self, extent, source_crs):
        """Transform a QgsRectangle to EPSG:3857."""
        target_crs = QgsCoordinateReferenceSystem("EPSG:3857")
        if source_crs == target_crs:
            return extent
        transform = QgsCoordinateTransform(source_crs, target_crs, QgsProject.instance())
        return transform.transformBoundingBox(extent)

    def _get_extent(self):
        """Return (xmin, xmax, ymin, ymax) in EPSG:3857 based on selected mode."""
        layer_id = self.raster_combo.currentData()
        layer = QgsProject.instance().mapLayer(layer_id) if layer_id else None

        if self.radio_canvas.isChecked():
            canvas = self.iface.mapCanvas()
            extent = canvas.extent()
            crs = canvas.mapSettings().destinationCrs()
            extent = self._to_3857(extent, crs)

        elif self.radio_layer.isChecked() and layer:
            extent = layer.extent()
            extent = self._to_3857(extent, layer.crs())

        elif self.radio_draw.isChecked() and self._drawn_extent:
            canvas = self.iface.mapCanvas()
            crs = canvas.mapSettings().destinationCrs()
            extent = self._to_3857(self._drawn_extent, crs)

        else:
            return None

        return (
            extent.xMinimum(), extent.xMaximum(),
            extent.yMinimum(), extent.yMaximum(),
        )

    def _on_export(self):
        """Collect parameters and emit export_requested."""
        layer_id = self.raster_combo.currentData()
        if not layer_id:
            return

        layer = QgsProject.instance().mapLayer(layer_id)
        if not layer or not isinstance(layer, QgsRasterLayer):
            return

        if not self.output_path.text():
            return

        # Determine clip input: either bounds tuple or GeoJSON path for masking
        mask_temp_dir = None
        if self.radio_mask.isChecked():
            vector_id = self.vector_combo.currentData()
            if not vector_id:
                return
            vector_layer = QgsProject.instance().mapLayer(vector_id)
            if not vector_layer or not isinstance(vector_layer, QgsVectorLayer):
                return
            # Export vector layer to temp GeoJSON — core will clip to its
            # bounds AND mask pixels outside the polygon (cutline)
            clip_input, mask_temp_dir = self._export_vector_to_geojson(vector_layer)
        else:
            clip_input = self._get_extent()
            if clip_input is None:
                return

        params = {
            "tiff_path": layer.source(),
            "input_geojson_or_bounds": clip_input,
            "stl_path": self.output_path.text(),
            "z_scale": self.z_scale.value(),
            "xy_scale": self.xy_scale.value(),
            "max_dimension_mm": self.max_dim.value(),
            "base_height": self.base_height.value(),
            "min_height_m": self.min_height.value(),
            "border": self.border.value(),
            "preview": False,
            "_mask_temp_dir": mask_temp_dir,
        }

        self.export_requested.emit(params)
