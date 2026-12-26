"""
Main plugin class for Terrain to STL.
"""

import os
from pathlib import Path

from qgis.PyQt.QtCore import QSettings, QTranslator, QCoreApplication, Qt, QThread, pyqtSignal
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction, QProgressBar, QMessageBox
from qgis.core import QgsProject, QgsRasterLayer, QgsMessageLog, Qgis
from qgis.gui import QgsMessageBar

from .terrain_to_stl_dialog import TerrainToStlDialog
from .core.terrain2stl import dem_to_stl


class StlExportWorker(QThread):
    """Background worker thread for STL export to keep QGIS responsive."""

    progress = pyqtSignal(int, str)
    finished = pyqtSignal(dict)
    error = pyqtSignal(str)

    def __init__(self, params):
        super().__init__()
        # Pop internal keys not accepted by dem_to_stl
        self._mask_temp_dir = params.pop("_mask_temp_dir", None)
        self.params = params

    def run(self):
        try:
            result = dem_to_stl(
                **self.params,
                progress_callback=lambda pct, msg: self.progress.emit(pct, msg),
            )
            self.finished.emit(result)
        except Exception as e:
            self.error.emit(str(e))
        finally:
            if self._mask_temp_dir:
                import shutil
                shutil.rmtree(self._mask_temp_dir, ignore_errors=True)


class TerrainToStlPlugin:
    """QGIS Plugin: Convert DEM rasters to 3D-printable STL models."""

    def __init__(self, iface):
        self.iface = iface
        self.plugin_dir = os.path.dirname(__file__)
        self.actions = []
        self.menu = "&Terrain to STL"
        self.toolbar = self.iface.addToolBar("Terrain to STL")
        self.toolbar.setObjectName("TerrainToStlToolbar")
        self.dialog = None
        self.worker = None
        self.progress_bar = None

    def add_action(self, icon_path, text, callback, add_to_menu=True, add_to_toolbar=True):
        icon = QIcon(icon_path)
        action = QAction(icon, text, self.iface.mainWindow())
        action.triggered.connect(callback)
        action.setEnabled(True)

        if add_to_toolbar:
            self.toolbar.addAction(action)
        if add_to_menu:
            self.iface.addPluginToMenu(self.menu, action)

        self.actions.append(action)
        return action

    def initGui(self):
        icon_path = os.path.join(self.plugin_dir, "icon.png")
        self.add_action(
            icon_path,
            text="Export Terrain to STL",
            callback=self.run,
            add_to_menu=True,
            add_to_toolbar=True,
        )

    def unload(self):
        for action in self.actions:
            self.iface.removePluginMenu("&Terrain to STL", action)
            self.iface.removeToolBarIcon(action)
        del self.toolbar
        self.iface.messageBar().clearWidgets()

    def run(self):
        """Open the dialog when the plugin button is clicked."""
        if self.dialog is None:
            self.dialog = TerrainToStlDialog(self.iface)
            self.dialog.export_requested.connect(self.on_export_requested)

        # Populate raster layers
        self.dialog.populate_raster_layers()
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()

    def on_export_requested(self, params):
        """Handle export request from the dialog."""
        # Validate
        if not params.get("tiff_path"):
            QMessageBox.warning(None, "Terrain to STL", "Please select a DEM raster layer.")
            return

        if not params.get("stl_path"):
            QMessageBox.warning(None, "Terrain to STL", "Please choose an output STL path.")
            return

        # Close dialog
        if self.dialog:
            self.dialog.hide()

        # Create a fresh progress bar (clearWidgets() deletes the previous one)
        self.progress_bar = QProgressBar()
        self.progress_bar.setMaximum(100)
        self.progress_bar.setMaximumWidth(200)
        self.progress_bar.setValue(0)
        self.iface.messageBar().pushWidget(self.progress_bar)
        self.iface.messageBar().pushMessage(
            "Terrain to STL", "Starting export...", level=Qgis.Info, duration=5
        )

        # Start worker thread
        self.worker = StlExportWorker(params)
        self.worker.progress.connect(self.on_progress)
        self.worker.finished.connect(self.on_finished)
        self.worker.error.connect(self.on_error)
        self.worker.start()

    def on_progress(self, pct, msg):
        if self.progress_bar:
            self.progress_bar.setValue(pct)
        QgsMessageLog.logMessage(f"[{pct}%] {msg}", "Terrain to STL", Qgis.Info)

    def on_finished(self, result):
        self.iface.messageBar().clearWidgets()
        self.progress_bar = None
        msg = (
            f"STL exported successfully!\n\n"
            f"File: {result['stl_path']}\n"
            f"Dimensions: {result['width_mm']:.1f} x {result['depth_mm']:.1f} x {result['height_mm']:.1f} mm\n"
            f"Vertices: {result['vertex_count']:,}  Faces: {result['face_count']:,}"
        )
        self.iface.messageBar().pushMessage("Terrain to STL", msg, level=Qgis.Success, duration=10)
        QMessageBox.information(None, "Terrain to STL", msg)

    def on_error(self, error_msg):
        self.iface.messageBar().clearWidgets()
        self.progress_bar = None
        self.iface.messageBar().pushMessage(
            "Terrain to STL", f"Export failed: {error_msg}", level=Qgis.Critical, duration=10
        )
        QMessageBox.critical(None, "Terrain to STL - Error", f"Export failed:\n\n{error_msg}")
