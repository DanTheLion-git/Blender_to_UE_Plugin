"""
properties.py – UEExportSettings PropertyGroup
Registered on bpy.types.Scene as scene.ue_export_settings.
"""

import bpy
from bpy.props import (
    StringProperty,
    BoolProperty,
    EnumProperty,
    FloatProperty,
)
from bpy.types import PropertyGroup


class UEExportSettings(PropertyGroup):
    """All settings surfaced in the UE Export panel."""

    # ── Export path ──────────────────────────────────────────────────────────
    export_path: StringProperty(
        name="Export Path",
        description="Destination folder for exported FBX, textures, and material JSON",
        subtype="DIR_PATH",
        default="//",
    )

    # ── Export type ──────────────────────────────────────────────────────────
    export_type: EnumProperty(
        name="Export Type",
        description="What kind of asset to export",
        items=[
            ("STATIC_MESH",    "Static Mesh",    "Export as a static (non-animated) mesh"),
            ("SKELETAL_MESH",  "Skeletal Mesh",  "Export mesh + armature for skinned characters"),
            ("ANIMATION_ONLY", "Animation Only", "Export animations from the active armature"),
        ],
        default="STATIC_MESH",
    )

    # ── Animation ────────────────────────────────────────────────────────────
    export_animations: BoolProperty(
        name="Export Animations",
        description="Bake and export NLA / action animations",
        default=True,
    )
    export_all_actions: BoolProperty(
        name="All Actions",
        description="Export every action in the blend file",
        default=True,
    )
    export_active_action_only: BoolProperty(
        name="Active Action Only",
        description="Export only the currently active action",
        default=False,
    )

    # ── Transform / mesh prep ────────────────────────────────────────────────
    apply_transforms: BoolProperty(
        name="Apply Transforms",
        description="Apply scale, rotation, and location before export (recommended)",
        default=True,
    )
    triangulate: BoolProperty(
        name="Triangulate",
        description="Add a Triangulate modifier before export so UE receives tris",
        default=True,
    )
    auto_smooth: BoolProperty(
        name="Auto Smooth",
        description="Enable custom normals / auto-smooth on the mesh",
        default=True,
    )
    auto_smooth_angle: FloatProperty(
        name="Smooth Angle",
        description="Angle threshold for auto-smooth (degrees)",
        default=30.0,
        min=0.0,
        max=180.0,
        subtype="ANGLE",  # displays as degrees in the UI
    )

    # ── Textures ─────────────────────────────────────────────────────────────
    export_textures: BoolProperty(
        name="Export Textures",
        description="Copy textures referenced by materials to the export folder",
        default=True,
    )
    flip_normal_green: BoolProperty(
        name="Flip Normal Green Channel",
        description=(
            "Convert normal maps from OpenGL (Blender) to DirectX (UE) convention "
            "by inverting the green channel"
        ),
        default=True,
    )
    pack_orm: BoolProperty(
        name="Pack ORM Texture",
        description=(
            "Combine AO (R), Roughness (G), Metallic (B) into a single ORM texture "
            "as recommended by Unreal Engine"
        ),
        default=False,
    )
    generate_material_json: BoolProperty(
        name="Generate Material JSON",
        description="Write a .json file describing the material graph for the UE companion script",
        default=True,
    )

    # ── Smoothing export type ─────────────────────────────────────────────────
    smoothing_type: EnumProperty(
        name="FBX Smoothing",
        description="How smoothing groups are written into the FBX file",
        items=[
            ("FACE", "Face",    "Per-face smoothing groups – most reliable for UE"),
            ("EDGE", "Edge",    "Edge-split smoothing"),
            ("OFF",  "Off",     "No smoothing data exported"),
        ],
        default="FACE",
    )


# ── Registration ──────────────────────────────────────────────────────────────

def register():
    bpy.utils.register_class(UEExportSettings)
    bpy.types.Scene.ue_export_settings = bpy.props.PointerProperty(type=UEExportSettings)


def unregister():
    del bpy.types.Scene.ue_export_settings
    bpy.utils.unregister_class(UEExportSettings)
