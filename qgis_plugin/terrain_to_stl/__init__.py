def classFactory(iface):
    from .terrain_to_stl_plugin import TerrainToStlPlugin
    return TerrainToStlPlugin(iface)
