"""
operators.py – Blender operators for the UE Export addon.

Operators
---------
UE_OT_ExportSelected    – Main export pipeline
UE_OT_PrepareMesh       – Apply transforms / fix normals / triangulate
UE_OT_ValidateScene     – Pre-flight checks with a results popup
UE_OT_FlipNormalMap     – Flip G channel of the active material's normal map
UE_OT_BrowseExportPath  – Open a directory browser to pick the export path
"""

import os
import math
import bpy
from bpy.types import Operator
from bpy.props import StringProperty

from .export_utils    import run_full_export
from .mesh_utils      import (
    prepare_mesh_for_export,
    validate_armature,
    get_armature_for_mesh,
    apply_transforms,
)
from .material_utils  import get_texture_for_slot, get_principled_bsdf, flip_normal_green_channel


# ── Shared helpers ────────────────────────────────────────────────────────────

def _report_lines(operator: Operator, success: bool, messages: list[str]) -> None:
    """
    Emit each message as a Blender report and show a pop-up dialog.
    """
    level = {"INFO"} if success else {"WARNING"}
    for msg in messages:
        operator.report(level, msg)


class _ResultsPopup(Operator):
    """Internal helper: display a scrollable results popup."""
    bl_idname = "ue_export.results_popup"
    bl_label  = "Export Results"

    lines: StringProperty(default="")

    def execute(self, context):
        return {"FINISHED"}

    def invoke(self, context, event):
        return context.window_manager.invoke_props_dialog(self, width=500)

    def draw(self, context):
        layout = self.layout
        for line in self.lines.split("\n"):
            layout.label(text=line[:90])  # clamp to avoid overflow


# ── 1. Export Selected ────────────────────────────────────────────────────────

class UE_OT_ExportSelected(Operator):
    """Run the full UE export pipeline on the selected objects."""

    bl_idname     = "ue_export.export_selected"
    bl_label      = "Export to Unreal Engine"
    bl_description = (
        "Export the selected mesh (and armature) as FBX, copy textures, "
        "and generate material JSON files for Unreal Engine"
    )

    @classmethod
    def poll(cls, context: bpy.types.Context) -> bool:
        return (
            context.mode == "OBJECT"
            and any(o.type == "MESH" for o in context.selected_objects)
        )

    def execute(self, context: bpy.types.Context):
        settings = context.scene.ue_export_settings

        # Validate export path
        export_path = bpy.path.abspath(settings.export_path)
        if not export_path or export_path in ("//", "/"):
            self.report({"ERROR"}, "Please set a valid Export Path before exporting.")
            return {"CANCELLED"}

        # Run pipeline
        success, messages = run_full_export(context, settings)

        summary = "\n".join(messages)
        # Show popup
        bpy.ops.ue_export.results_popup("INVOKE_DEFAULT", lines=summary)

        overall = {"INFO"} if success else {"WARNING"}
        self.report(overall, messages[-1] if messages else "Done")
        return {"FINISHED"} if success else {"CANCELLED"}


# ── 2. Prepare Mesh ───────────────────────────────────────────────────────────

class UE_OT_PrepareMesh(Operator):
    """Apply transforms, fix normals, and triangulate the selected mesh(es)."""

    bl_idname      = "ue_export.prepare_mesh"
    bl_label       = "Prepare Mesh for UE"
    bl_description = (
        "Apply scale/rotation/location, enable auto-smooth, and triangulate "
        "the selected mesh objects based on current settings"
    )

    @classmethod
    def poll(cls, context: bpy.types.Context) -> bool:
        return (
            context.mode == "OBJECT"
            and any(o.type == "MESH" for o in context.selected_objects)
        )

    def execute(self, context: bpy.types.Context):
        settings = context.scene.ue_export_settings
        all_messages: list[str] = []

        meshes = [o for o in context.selected_objects if o.type == "MESH"]
        for obj in meshes:
            msgs = prepare_mesh_for_export(obj, settings)
            all_messages += msgs
            all_messages.append(f"'{obj.name}' prepared.")

        for msg in all_messages:
            self.report({"INFO"}, msg)

        self.report({"INFO"}, f"Prepared {len(meshes)} mesh(es).")
        return {"FINISHED"}


# ── 3. Validate Scene ─────────────────────────────────────────────────────────

class UE_OT_ValidateScene(Operator):
    """Run pre-flight checks and report any issues to the user."""

    bl_idname      = "ue_export.validate_scene"
    bl_label       = "Validate Scene"
    bl_description = "Check selection, armature, transforms, and settings before exporting"

    @classmethod
    def poll(cls, context: bpy.types.Context) -> bool:
        return context.mode == "OBJECT"

    def execute(self, context: bpy.types.Context):
        settings = context.scene.ue_export_settings
        warnings: list[str] = []
        errors:   list[str] = []

        # ── Export path ───────────────────────────────────────────────────
        export_path = bpy.path.abspath(settings.export_path)
        if not export_path or export_path in ("//", "/"):
            errors.append("Export path is not set.")

        # ── Selection ─────────────────────────────────────────────────────
        meshes = [o for o in context.selected_objects if o.type == "MESH"]
        if not meshes:
            errors.append("No MESH objects are selected.")

        # ── Armature check for skeletal exports ───────────────────────────
        if settings.export_type in ("SKELETAL_MESH", "ANIMATION_ONLY"):
            arm = None
            if meshes:
                arm = get_armature_for_mesh(meshes[0])
            if arm is None:
                arm = next(
                    (o for o in context.selected_objects if o.type == "ARMATURE"), None
                )
            if arm is None:
                errors.append(
                    "Skeletal/Animation export selected but no armature found. "
                    "Ensure the mesh has an Armature modifier, or select the armature."
                )
            else:
                warnings += validate_armature(arm)

        # ── Transform check ───────────────────────────────────────────────
        for obj in meshes:
            scale = obj.scale
            for axis, val in zip("XYZ", scale):
                if abs(val - 1.0) > 0.01:
                    warnings.append(
                        f"'{obj.name}' scale.{axis}={val:.3f} "
                        f"(Enable 'Apply Transforms' or apply manually)"
                    )
            rotation = obj.rotation_euler
            for axis, val in zip("XYZ", rotation):
                if abs(val) > 0.01:
                    warnings.append(
                        f"'{obj.name}' rotation.{axis}={math.degrees(val):.1f}° "
                        f"(Enable 'Apply Transforms' or apply manually)"
                    )

        # ── Material / texture check ──────────────────────────────────────
        for obj in meshes:
            for slot in obj.material_slots:
                mat = slot.material
                if mat is None:
                    warnings.append(f"'{obj.name}' has an empty material slot.")
                    continue
                if not mat.use_nodes:
                    warnings.append(
                        f"Material '{mat.name}' does not use nodes – "
                        "texture export will be skipped for this material."
                    )

        # ── Summary ───────────────────────────────────────────────────────
        lines: list[str] = []
        if errors:
            lines += [f"ERROR: {e}" for e in errors]
        if warnings:
            lines += [f"WARNING: {w}" for w in warnings]
        if not errors and not warnings:
            lines = ["All checks passed – ready to export!"]

        bpy.ops.ue_export.results_popup("INVOKE_DEFAULT", lines="\n".join(lines))
        level = {"ERROR"} if errors else ({"WARNING"} if warnings else {"INFO"})
        self.report(level, lines[0])
        return {"FINISHED"}


# ── 4. Flip Normal Map ────────────────────────────────────────────────────────

class UE_OT_FlipNormalMap(Operator):
    """Flip the green channel of the active material's normal map texture."""

    bl_idname      = "ue_export.flip_normal_map"
    bl_label       = "Flip Normal Map (G Channel)"
    bl_description = (
        "Convert the normal map of the active material from OpenGL convention "
        "(Blender) to DirectX convention (Unreal Engine) by inverting the green channel"
    )

    @classmethod
    def poll(cls, context: bpy.types.Context) -> bool:
        obj = context.active_object
        return (
            context.mode == "OBJECT"
            and obj is not None
            and obj.type == "MESH"
            and obj.active_material is not None
        )

    def execute(self, context: bpy.types.Context):
        mat = context.active_object.active_material
        principled = get_principled_bsdf(mat)
        if principled is None:
            self.report({"WARNING"}, f"No Principled BSDF found in '{mat.name}'.")
            return {"CANCELLED"}

        result = get_texture_for_slot(principled, "Normal")
        if result is None:
            self.report({"WARNING"}, f"No normal map texture found in '{mat.name}'.")
            return {"CANCELLED"}

        image, _node_type = result
        if image is None:
            self.report({"WARNING"}, "Normal map image is None.")
            return {"CANCELLED"}

        src_path = bpy.path.abspath(image.filepath)
        if not src_path or not os.path.isfile(src_path):
            self.report({"ERROR"}, f"Cannot find normal map file: '{src_path}'")
            return {"CANCELLED"}

        # Overwrite in-place (the flipped map replaces the original)
        success, result_msg = flip_normal_green_channel(src_path, src_path)
        if success:
            # Reload in Blender so the viewport updates
            image.reload()
            self.report({"INFO"}, f"Normal map flipped: {os.path.basename(src_path)}")
            return {"FINISHED"}
        else:
            self.report({"ERROR"}, result_msg)
            return {"CANCELLED"}


# ── 5. Browse Export Path ─────────────────────────────────────────────────────

class UE_OT_BrowseExportPath(Operator):
    """Open a directory browser to select the export folder."""

    bl_idname      = "ue_export.browse_export_path"
    bl_label       = "Browse Export Path"
    bl_description = "Open a file browser to choose the export destination folder"

    # The file browser populates this before calling execute()
    directory: StringProperty(subtype="DIR_PATH")

    @classmethod
    def poll(cls, context: bpy.types.Context) -> bool:
        return True

    def invoke(self, context: bpy.types.Context, event):
        context.window_manager.fileselect_add(self)
        return {"RUNNING_MODAL"}

    def execute(self, context: bpy.types.Context):
        context.scene.ue_export_settings.export_path = self.directory
        self.report({"INFO"}, f"Export path set to: {self.directory}")
        return {"FINISHED"}


# ── Registration ──────────────────────────────────────────────────────────────

_CLASSES = (
    _ResultsPopup,
    UE_OT_ExportSelected,
    UE_OT_PrepareMesh,
    UE_OT_ValidateScene,
    UE_OT_FlipNormalMap,
    UE_OT_BrowseExportPath,
)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
