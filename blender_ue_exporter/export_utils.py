"""
export_utils.py – FBX export orchestration and texture copy helpers.

All public functions return (success: bool, messages: list[str]) so callers
can surface errors/warnings without catching exceptions themselves.
"""

import os
import shutil

import bpy

from .mesh_utils import (
    prepare_mesh_for_export,
    validate_armature,
    select_export_hierarchy,
    get_armature_for_mesh,
    apply_transforms,
)
from .material_utils import (
    extract_material_textures,
    export_material_json,
    flip_normal_green_channel,
)

# Pillow is optional
try:
    from PIL import Image as PILImage
    HAS_PIL = True
except ImportError:
    HAS_PIL = False


# ── Texture helpers ───────────────────────────────────────────────────────────

def copy_texture(
    image: bpy.types.Image,
    dest_folder: str,
    flip_green: bool = False,
) -> tuple[bool, str]:
    """
    Copy *image* to *dest_folder*.  If *flip_green* is True the green channel
    is inverted for OpenGL → DirectX normal-map conversion.

    Returns (success, dest_path_or_error).
    """
    if image is None:
        return False, "copy_texture: image is None"

    os.makedirs(dest_folder, exist_ok=True)

    # Resolve source path
    try:
        src = bpy.path.abspath(image.filepath)
    except Exception:
        src = ""

    filename = bpy.path.basename(image.filepath) if image.filepath else f"{image.name}.png"
    dest = os.path.join(dest_folder, filename)

    # If the image is packed in the .blend (no filepath), save it first
    if not src or not os.path.isfile(src):
        try:
            image.save_render(dest)
            src = dest
        except Exception as exc:
            return False, f"copy_texture: could not save packed image '{image.name}': {exc}"

    if flip_green:
        success, result = flip_normal_green_channel(src, dest)
        return success, result

    try:
        if os.path.abspath(src) != os.path.abspath(dest):
            shutil.copy2(src, dest)
        return True, dest
    except Exception as exc:
        return False, f"copy_texture failed: {exc}"


def pack_orm_texture(
    ao_image: bpy.types.Image | None,
    roughness_image: bpy.types.Image | None,
    metallic_image: bpy.types.Image | None,
    dest_folder: str,
    name: str,
) -> tuple[bool, str]:
    """
    Combine AO (R), Roughness (G), Metallic (B) channels into a single ORM
    texture and write it to *dest_folder* as *name*_ORM.png.

    Returns (success, dest_path_or_error).  Requires Pillow.
    """
    if not HAS_PIL:
        return (
            False,
            "pack_orm_texture: Pillow not installed – run: python -m pip install Pillow",
        )

    os.makedirs(dest_folder, exist_ok=True)
    dest = os.path.join(dest_folder, f"{name}_ORM.png")

    def _load_channel(image: bpy.types.Image | None) -> "PILImage.Image | None":
        if image is None:
            return None
        try:
            path = bpy.path.abspath(image.filepath)
            if not os.path.isfile(path):
                return None
            img = PILImage.open(path).convert("L")
            return img
        except Exception:
            return None

    ao_ch   = _load_channel(ao_image)
    ro_ch   = _load_channel(roughness_image)
    me_ch   = _load_channel(metallic_image)

    # Determine canvas size from whichever channel is available
    size = None
    for ch in (ao_ch, ro_ch, me_ch):
        if ch is not None:
            size = ch.size
            break

    if size is None:
        return False, "pack_orm_texture: no valid source images found"

    from PIL import Image as _Image
    black = _Image.new("L", size, 0)

    r = ao_ch   if ao_ch   and ao_ch.size   == size else black
    g = ro_ch   if ro_ch   and ro_ch.size   == size else black
    b = me_ch   if me_ch   and me_ch.size   == size else black

    orm = _Image.merge("RGB", (r, g, b))
    try:
        orm.save(dest)
        return True, dest
    except Exception as exc:
        return False, f"pack_orm_texture save failed: {exc}"


# ── FBX export ────────────────────────────────────────────────────────────────

def export_fbx(
    context: bpy.types.Context,
    filepath: str,
    export_type: str,
    settings,
) -> tuple[bool, list[str]]:
    """
    Call bpy.ops.export_scene.fbx with UE-correct settings.

    *export_type* is one of 'STATIC_MESH', 'SKELETAL_MESH', 'ANIMATION_ONLY'.
    Returns (success, messages).
    """
    messages: list[str] = []
    is_skeletal = export_type in ("SKELETAL_MESH", "ANIMATION_ONLY")
    bake_anim   = is_skeletal and settings.export_animations

    object_types = {"MESH", "ARMATURE"} if is_skeletal else {"MESH"}

    try:
        result = bpy.ops.export_scene.fbx(
            filepath               = filepath,
            # Axes: Blender Z-up → UE Y-up coordinate system
            axis_forward           = "-Z",
            axis_up                = "Y",
            # Scale: 1 Blender unit = 1 metre; UE uses centimetres
            apply_unit_scale       = True,
            apply_scale_options    = "FBX_SCALE_ALL",
            # Objects
            use_selection          = True,
            object_types           = object_types,
            # Mesh
            use_mesh_modifiers     = True,
            mesh_smooth_type       = settings.smoothing_type,
            use_tspace             = True,   # export tangent/binormal for normal maps
            # Armature
            add_leaf_bones         = False,  # UE doesn't need leaf bones
            primary_bone_axis      = "Y",
            secondary_bone_axis    = "X",
            use_armature_deform_only = True,
            # Animation
            bake_anim                       = bake_anim,
            bake_anim_use_all_bones         = True,
            bake_anim_use_all_actions       = settings.export_all_actions,
            bake_anim_simplify_factor       = 0.0,
            bake_anim_force_startend_keying = True,
            # Textures – copied separately, not embedded
            path_mode              = "COPY",
            embed_textures         = False,
        )
        if "FINISHED" in result:
            messages.append(f"FBX exported: {filepath}")
            return True, messages
        else:
            messages.append(f"FBX export operator returned: {result}")
            return False, messages
    except Exception as exc:
        messages.append(f"FBX export exception: {exc}")
        return False, messages


# ── Full export orchestration ─────────────────────────────────────────────────

def run_full_export(
    context: bpy.types.Context,
    settings,
) -> tuple[bool, list[str]]:
    """
    Orchestrate the complete export pipeline:
      1. Validate inputs
      2. Prepare each selected mesh (transforms, normals, triangulate)
      3. Validate armature if skeletal
      4. Select hierarchy
      5. Export FBX
      6. Copy / convert textures
      7. Generate material JSON files

    Returns (overall_success, messages).
    """
    messages: list[str] = []

    export_path = bpy.path.abspath(settings.export_path)
    if not export_path:
        return False, ["Export path is not set."]

    os.makedirs(export_path, exist_ok=True)

    # Gather selected mesh objects
    selected_meshes = [
        obj for obj in context.selected_objects if obj.type == "MESH"
    ]
    if not selected_meshes:
        return False, ["No MESH objects are selected."]

    export_type = settings.export_type

    # ── 1. Validate armature for skeletal exports ─────────────────────────
    if export_type in ("SKELETAL_MESH", "ANIMATION_ONLY"):
        armature = get_armature_for_mesh(selected_meshes[0])
        if armature is None:
            # Maybe the user selected the armature directly
            armature = next(
                (o for o in context.selected_objects if o.type == "ARMATURE"), None
            )
        if armature is None:
            messages.append(
                "WARNING: No armature found for skeletal export. "
                "The FBX may be missing bone data."
            )
        else:
            messages += validate_armature(armature)

    # ── 2. Prepare meshes ─────────────────────────────────────────────────
    # Work on duplicates so the original scene is not permanently altered
    # (apply_transforms modifies the object; the user enabled that explicitly)
    for mesh_obj in selected_meshes:
        msgs = prepare_mesh_for_export(mesh_obj, settings)
        messages += msgs

    # ── 3. Select export hierarchy ────────────────────────────────────────
    # Re-select properly after all prepare steps which may have changed selection
    try:
        bpy.ops.object.select_all(action="DESELECT")
        for mesh_obj in selected_meshes:
            mesh_obj.select_set(True)
            armature = get_armature_for_mesh(mesh_obj)
            if armature:
                armature.select_set(True)
        if selected_meshes:
            context.view_layer.objects.active = selected_meshes[0]
    except Exception as exc:
        messages.append(f"Selection failed: {exc}")

    # ── 4. Export FBX ─────────────────────────────────────────────────────
    mesh_name = bpy.path.clean_name(selected_meshes[0].name)
    fbx_path  = os.path.join(export_path, f"{mesh_name}.fbx")

    success, fbx_msgs = export_fbx(context, fbx_path, export_type, settings)
    messages += fbx_msgs
    if not success:
        return False, messages

    # ── 5. Export textures and material data ──────────────────────────────
    if settings.export_textures:
        tex_folder = os.path.join(export_path, "Textures")
        os.makedirs(tex_folder, exist_ok=True)

        processed_images: set[str] = set()  # avoid duplicate processing

        for mesh_obj in selected_meshes:
            for mat_slot in mesh_obj.material_slots:
                mat = mat_slot.material
                if mat is None:
                    continue

                tex_data = extract_material_textures(mat)

                for slot_key, info in tex_data.items():
                    image: bpy.types.Image | None = info["image"]
                    if image is None:
                        continue
                    if image.name in processed_images:
                        continue
                    processed_images.add(image.name)

                    do_flip = info["invert_green"] and settings.flip_normal_green
                    ok, result = copy_texture(image, tex_folder, flip_green=do_flip)
                    if ok:
                        messages.append(f"Texture copied: {os.path.basename(result)}")
                    else:
                        messages.append(f"Texture warning: {result}")

                # ORM packing (optional)
                if settings.pack_orm:
                    ao_info   = tex_data.get("ao",        {})
                    ro_info   = tex_data.get("roughness",  {})
                    me_info   = tex_data.get("metallic",   {})
                    ok, result = pack_orm_texture(
                        ao_image        = ao_info.get("image"),
                        roughness_image = ro_info.get("image"),
                        metallic_image  = me_info.get("image"),
                        dest_folder     = tex_folder,
                        name            = bpy.path.clean_name(mat.name),
                    )
                    if ok:
                        messages.append(f"ORM texture packed: {os.path.basename(result)}")
                    else:
                        messages.append(f"ORM pack warning: {result}")

                # Material JSON
                if settings.generate_material_json:
                    json_folder = os.path.join(export_path, "Materials")
                    ok, result = export_material_json(mat, json_folder)
                    if ok:
                        messages.append(f"Material JSON: {os.path.basename(result)}")
                    else:
                        messages.append(f"Material JSON warning: {result}")

    messages.append("Export complete.")
    return True, messages
