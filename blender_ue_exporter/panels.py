"""
panels.py – N-panel sidebar for the UE Export addon.

Tab: "UE Export"  (3D View → Sidebar → UE Export)

Sections
--------
1. Export Path
2. Export Type
3. Mesh Preparation
4. Animation         (skeletal / animation only)
5. Textures
6. Smoothing
7. Action buttons
"""

import bpy
from bpy.types import Panel

CATEGORY = "UE Export"


class UE_PT_ExportPanel(Panel):
    """Main UE Export sidebar panel."""

    bl_label       = "UE Exporter"
    bl_idname      = "UE_PT_export_panel"
    bl_space_type  = "VIEW_3D"
    bl_region_type = "UI"
    bl_category    = CATEGORY

    def draw(self, context: bpy.types.Context) -> None:
        layout = self.layout
        settings = context.scene.ue_export_settings

        # ── 1. Export Path ────────────────────────────────────────────────
        box = layout.box()
        box.label(text="Export Path", icon="FILE_FOLDER")
        row = box.row(align=True)
        row.prop(settings, "export_path", text="")
        row.operator("ue_export.browse_export_path", text="", icon="FILEBROWSER")

        # ── 2. Export Type ────────────────────────────────────────────────
        box = layout.box()
        box.label(text="Export Type", icon="MESH_DATA")
        col = box.column(align=True)
        col.prop(settings, "export_type", expand=True)

        # ── 3. Mesh Preparation ───────────────────────────────────────────
        box = layout.box()
        box.label(text="Mesh Preparation", icon="MODIFIER")

        row = box.row()
        row.prop(settings, "apply_transforms")

        row = box.row()
        row.prop(settings, "triangulate")

        row = box.row()
        row.prop(settings, "auto_smooth")
        sub = box.row()
        sub.enabled = settings.auto_smooth
        sub.prop(settings, "auto_smooth_angle", slider=True)

        # ── 4. Animation (skeletal / animation_only only) ─────────────────
        if settings.export_type in ("SKELETAL_MESH", "ANIMATION_ONLY"):
            box = layout.box()
            box.label(text="Animation", icon="ACTION")
            box.prop(settings, "export_animations")
            sub = box.column()
            sub.enabled = settings.export_animations
            sub.prop(settings, "export_all_actions")
            sub.prop(settings, "export_active_action_only")

        # ── 5. Textures ───────────────────────────────────────────────────
        box = layout.box()
        box.label(text="Textures & Materials", icon="MATERIAL")
        box.prop(settings, "export_textures")

        sub = box.column()
        sub.enabled = settings.export_textures
        sub.prop(settings, "flip_normal_green")
        sub.prop(settings, "pack_orm")
        sub.prop(settings, "generate_material_json")

        # Standalone normal-flip tool
        sub.separator()
        sub.operator(
            "ue_export.flip_normal_map",
            text="Flip Active Normal Map",
            icon="IMAGE_DATA",
        )

        # ── 6. Smoothing ──────────────────────────────────────────────────
        box = layout.box()
        box.label(text="FBX Smoothing", icon="NORMALS_VERTEX_FACE")
        box.prop(settings, "smoothing_type", expand=True)

        # ── 7. Action buttons ─────────────────────────────────────────────
        layout.separator()
        row = layout.row(align=True)
        row.scale_y = 1.2
        row.operator(
            "ue_export.validate_scene",
            text="Validate",
            icon="CHECKMARK",
        )
        row.operator(
            "ue_export.prepare_mesh",
            text="Prepare Mesh",
            icon="MODIFIER_ON",
        )

        layout.separator()
        export_row = layout.row()
        export_row.scale_y = 1.6
        export_row.operator(
            "ue_export.export_selected",
            text="EXPORT  →  UE",
            icon="EXPORT",
        )


# ── Registration ──────────────────────────────────────────────────────────────

_CLASSES = (UE_PT_ExportPanel,)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
