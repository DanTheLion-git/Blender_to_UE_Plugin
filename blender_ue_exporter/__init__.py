bl_info = {
    "name": "Blender to Unreal Engine Exporter",
    "author": "LionsAlliance",
    "version": (1, 0, 0),
    "blender": (4, 0, 0),
    "location": "View3D > Sidebar > UE Export",
    "description": (
        "Export static meshes, skinned characters, animations, and materials "
        "to Unreal Engine with correct normals, scale, bone axes, and texture conversion."
    ),
    "category": "Import-Export",
}

import bpy
from . import properties, operators, panels


def register():
    properties.register()
    operators.register()
    panels.register()


def unregister():
    panels.unregister()
    operators.unregister()
    properties.unregister()
