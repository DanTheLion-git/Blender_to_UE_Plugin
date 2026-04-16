"""
mesh_utils.py – Mesh / armature preparation helpers.

All functions operate on already-selected objects in OBJECT mode and return
a list of human-readable warning strings so callers can surface them to the
user without crashing the export.
"""

import math
import bpy


# ── Transform helpers ─────────────────────────────────────────────────────────

def apply_transforms(obj: bpy.types.Object) -> list[str]:
    """
    Apply scale, rotation, and location to *obj* in-place.
    Returns a list of warning strings (empty if all went well).
    """
    warnings: list[str] = []
    if obj is None:
        return ["apply_transforms: received None object"]

    # We need the object to be in the active selection to call bpy.ops.object.transform_apply
    prev_active = bpy.context.view_layer.objects.active
    prev_selected = [o for o in bpy.context.selected_objects]

    # Deselect all, select only target
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj

    try:
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    except Exception as exc:
        warnings.append(f"apply_transforms failed on '{obj.name}': {exc}")

    # Restore previous selection
    bpy.ops.object.select_all(action="DESELECT")
    for o in prev_selected:
        try:
            o.select_set(True)
        except Exception:
            pass
    if prev_active:
        try:
            bpy.context.view_layer.objects.active = prev_active
        except Exception:
            pass

    return warnings


# ── Normal helpers ────────────────────────────────────────────────────────────

def fix_normals(obj: bpy.types.Object, angle_degrees: float = 30.0) -> list[str]:
    """
    Enable custom split normals (auto-smooth) on *obj* and recalculate
    normals pointing outward.

    In Blender 4.x the mesh-level auto_smooth_angle property was removed;
    smooth-by-angle is now a geometry node modifier.  We handle both the
    legacy path (3.x) and the 4.x path.
    """
    warnings: list[str] = []
    if obj is None or obj.type != "MESH":
        return ["fix_normals: object is None or not a MESH"]

    mesh: bpy.types.Mesh = obj.data
    angle_rad = math.radians(angle_degrees)

    # ── Blender 4.x: use Smooth by Angle modifier ──────────────────────────
    if bpy.app.version >= (4, 0, 0):
        # Check if a "Smooth by Angle" modifier already exists
        existing = next(
            (m for m in obj.modifiers if m.type == "NODES"
             and m.node_group and "Smooth by Angle" in m.node_group.name),
            None,
        )
        if not existing:
            try:
                bpy.ops.object.select_all(action="DESELECT")
                obj.select_set(True)
                bpy.context.view_layer.objects.active = obj
                # Add the built-in Smooth by Angle node group modifier
                bpy.ops.object.shade_smooth_by_angle(angle=angle_rad)
            except Exception as exc:
                warnings.append(
                    f"fix_normals (4.x shade_smooth_by_angle) failed on "
                    f"'{obj.name}': {exc}"
                )
    else:
        # ── Blender 3.x legacy path ───────────────────────────────────────
        try:
            mesh.use_auto_smooth = True
            mesh.auto_smooth_angle = angle_rad
        except AttributeError:
            warnings.append(
                f"fix_normals: mesh '{obj.name}' does not support use_auto_smooth"
            )

    # Recalculate normals from outside (requires edit mode)
    prev_active = bpy.context.view_layer.objects.active
    try:
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.normals_make_consistent(inside=False)
        bpy.ops.object.mode_set(mode="OBJECT")
    except Exception as exc:
        warnings.append(f"fix_normals recalc failed on '{obj.name}': {exc}")
        try:
            bpy.ops.object.mode_set(mode="OBJECT")
        except Exception:
            pass
    finally:
        if prev_active:
            try:
                bpy.context.view_layer.objects.active = prev_active
            except Exception:
                pass

    return warnings


# ── Triangulation ─────────────────────────────────────────────────────────────

def triangulate_mesh(obj: bpy.types.Object) -> list[str]:
    """
    Add a Triangulate modifier to *obj* (if not already present) and apply it.
    """
    warnings: list[str] = []
    if obj is None or obj.type != "MESH":
        return ["triangulate_mesh: object is None or not a MESH"]

    # Skip if already triangulated
    existing = next((m for m in obj.modifiers if m.type == "TRIANGULATE"), None)
    if existing is None:
        mod = obj.modifiers.new(name="Triangulate_UE", type="TRIANGULATE")
        mod.keep_custom_normals = True

    prev_active = bpy.context.view_layer.objects.active
    try:
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        # Apply all modifiers up through Triangulate
        bpy.ops.object.convert(target="MESH")
    except Exception as exc:
        warnings.append(f"triangulate_mesh failed on '{obj.name}': {exc}")
    finally:
        if prev_active:
            try:
                bpy.context.view_layer.objects.active = prev_active
            except Exception:
                pass

    return warnings


# ── High-level preparation ────────────────────────────────────────────────────

def prepare_mesh_for_export(
    obj: bpy.types.Object,
    settings,  # UEExportSettings PropertyGroup
) -> list[str]:
    """
    Run all preparation steps on *obj* according to *settings*.
    Returns accumulated warnings.
    """
    warnings: list[str] = []

    if obj is None or obj.type != "MESH":
        return [f"prepare_mesh_for_export: '{getattr(obj, 'name', obj)}' is not a MESH"]

    if settings.apply_transforms:
        warnings += apply_transforms(obj)

    if settings.auto_smooth:
        warnings += fix_normals(obj, math.degrees(settings.auto_smooth_angle))

    if settings.triangulate:
        warnings += triangulate_mesh(obj)

    return warnings


# ── Armature helpers ──────────────────────────────────────────────────────────

def validate_armature(armature_obj: bpy.types.Object) -> list[str]:
    """
    Validate that *armature_obj* is ready for UE export.
    Checks that scale is ~1 and rotation is ~0 on all axes.
    """
    warnings: list[str] = []
    if armature_obj is None or armature_obj.type != "ARMATURE":
        return ["validate_armature: not an ARMATURE object"]

    scale = armature_obj.scale
    for axis, val in zip("XYZ", scale):
        if abs(val - 1.0) > 0.001:
            warnings.append(
                f"Armature '{armature_obj.name}' scale.{axis} = {val:.4f} "
                f"(should be 1.0 – apply transforms before export)"
            )

    rotation = armature_obj.rotation_euler
    for axis, val in zip("XYZ", rotation):
        if abs(val) > 0.001:
            warnings.append(
                f"Armature '{armature_obj.name}' rotation.{axis} = "
                f"{math.degrees(val):.2f}° (should be 0 – apply transforms before export)"
            )

    return warnings


def get_armature_for_mesh(mesh_obj: bpy.types.Object):
    """Return the Armature object driving *mesh_obj* via an Armature modifier, or None."""
    if mesh_obj is None or mesh_obj.type != "MESH":
        return None
    for mod in mesh_obj.modifiers:
        if mod.type == "ARMATURE" and mod.object is not None:
            return mod.object
    return None


def select_export_hierarchy(obj: bpy.types.Object) -> list[str]:
    """
    Deselect everything, then select *obj* and its driving armature (if any).
    Returns warnings.
    """
    warnings: list[str] = []
    try:
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj

        armature = get_armature_for_mesh(obj)
        if armature:
            armature.select_set(True)
    except Exception as exc:
        warnings.append(f"select_export_hierarchy failed: {exc}")

    return warnings
