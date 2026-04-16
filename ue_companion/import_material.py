"""
import_material.py – Unreal Engine companion script.

Run this inside Unreal Engine's Python console:
    Edit > Execute Python Script > select this file

Reads material_name.json files produced by the Blender UE Exporter addon
and creates UE Material assets with correct texture sample nodes, channel
flags, and Material input connections.

Configuration
-------------
Edit the variables in the CONFIG block below before running.
"""

import json
import os
import unreal

# ══════════════════════════════════════════════════════════════════════════════
# CONFIG – edit these before running
# ══════════════════════════════════════════════════════════════════════════════

# Folder on disk where the Blender addon wrote the .json file(s)
MATERIAL_JSON_FOLDER = "C:/ExportedAssets/Materials"

# Folder on disk where textures were copied by the Blender addon
TEXTURE_FOLDER = "C:/ExportedAssets/Textures"

# UE Content Browser destination for materials
UE_MATERIAL_DEST = "/Game/Materials"

# UE Content Browser destination for textures
UE_TEXTURE_DEST = "/Game/Textures"

# ══════════════════════════════════════════════════════════════════════════════


# ── Helpers ───────────────────────────────────────────────────────────────────

def _sanitize_name(name: str) -> str:
    """Replace characters that are invalid in UE asset names."""
    for ch in " .:-|/\\":
        name = name.replace(ch, "_")
    return name


def _import_texture(file_path: str, ue_dest_folder: str, is_linear: bool) -> unreal.Texture2D | None:
    """
    Import a texture file into UE and return the asset object.
    If *is_linear* is True, the sRGB flag is disabled (for metallic / roughness
    / normal / AO maps that must be treated as linear data).
    """
    if not file_path or not os.path.isfile(file_path):
        unreal.log_warning(f"_import_texture: file not found: {file_path}")
        return None

    asset_tools = unreal.AssetToolsHelpers.get_asset_tools()
    tex_name    = _sanitize_name(os.path.splitext(os.path.basename(file_path))[0])
    asset_path  = f"{ue_dest_folder}/{tex_name}"

    # Skip if already imported
    if unreal.EditorAssetLibrary.does_asset_exist(asset_path):
        unreal.log(f"Texture already exists, reusing: {asset_path}")
        texture = unreal.EditorAssetLibrary.load_asset(asset_path)
    else:
        # Build import task
        task = unreal.AssetImportTask()
        task.set_editor_property("filename", file_path)
        task.set_editor_property("destination_path", ue_dest_folder)
        task.set_editor_property("destination_name", tex_name)
        task.set_editor_property("replace_existing", True)
        task.set_editor_property("automated", True)
        task.set_editor_property("save", True)

        asset_tools.import_asset_tasks([task])
        texture = unreal.EditorAssetLibrary.load_asset(asset_path)

    if texture is None:
        unreal.log_warning(f"_import_texture: import failed for {file_path}")
        return None

    # Apply sRGB flag
    if is_linear:
        texture.set_editor_property("srgb", False)
        unreal.EditorAssetLibrary.save_asset(asset_path)

    return texture


def _make_or_load_material(mat_name: str, ue_dest: str) -> unreal.Material:
    """Return an existing UE Material asset or create a blank one."""
    safe_name  = _sanitize_name(mat_name)
    asset_path = f"{ue_dest}/M_{safe_name}"

    if unreal.EditorAssetLibrary.does_asset_exist(asset_path):
        unreal.log(f"Material already exists, reusing: {asset_path}")
        return unreal.EditorAssetLibrary.load_asset(asset_path)

    asset_tools = unreal.AssetToolsHelpers.get_asset_tools()
    material    = asset_tools.create_asset(
        f"M_{safe_name}",
        ue_dest,
        unreal.Material,
        unreal.MaterialFactoryNew(),
    )
    return material


# ── Slot definitions ──────────────────────────────────────────────────────────
# Maps JSON slot key → (UE material property name, is_linear)
SLOT_CONFIG = {
    "base_color": ("MP_BASE_COLOR",  False),
    "metallic":   ("MP_METALLIC",    True),
    "roughness":  ("MP_ROUGHNESS",   True),
    "normal":     ("MP_NORMAL",      True),
    "emission":   ("MP_EMISSIVE_COLOR", False),
    "alpha":      ("MP_OPACITY",     True),
    "ao":         (None,             True),   # AO has no dedicated UE material pin; used in ORM
}


# ── Main import function ──────────────────────────────────────────────────────

def import_material_from_json(json_path: str) -> None:
    """
    Read *json_path* (written by the Blender addon) and create / update a
    UE Material asset.
    """
    if not os.path.isfile(json_path):
        unreal.log_error(f"JSON not found: {json_path}")
        return

    with open(json_path, "r", encoding="utf-8") as fh:
        data = json.load(fh)

    mat_name   = data.get("material_name", "UnknownMaterial")
    tex_data   = data.get("textures", {})

    unreal.log(f"Importing material: {mat_name}")

    material = _make_or_load_material(mat_name, UE_MATERIAL_DEST)
    if material is None:
        unreal.log_error(f"Could not create/load material asset for '{mat_name}'")
        return

    mel = unreal.MaterialEditingLibrary

    # Track node positions so they do not overlap
    node_x = -800
    node_y = 0

    for slot_key, slot_info in SLOT_CONFIG.items():
        ue_pin, is_linear = slot_info

        tex_entry = tex_data.get(slot_key, {})
        file_path = tex_entry.get("file_path", "")
        override_linear = tex_entry.get("is_linear", is_linear)

        # Resolve file path: prefer the exported copy in TEXTURE_FOLDER
        if file_path:
            local_copy = os.path.join(TEXTURE_FOLDER, os.path.basename(file_path))
            if os.path.isfile(local_copy):
                file_path = local_copy

        if not file_path or not os.path.isfile(file_path):
            continue  # slot has no texture

        # Import texture
        texture = _import_texture(file_path, UE_TEXTURE_DEST, override_linear)
        if texture is None:
            continue

        # Add TextureSample node to the material
        tex_node = mel.create_material_expression(
            material,
            unreal.MaterialExpressionTextureSample,
            node_x,
            node_y,
        )
        tex_node.set_editor_property("texture", texture)

        # Normal maps need Sampler Type = Normal
        if slot_key == "normal":
            tex_node.set_editor_property(
                "sampler_type",
                unreal.MaterialSamplerType.SAMPLERTYPE_NORMAL,
            )
        elif override_linear:
            tex_node.set_editor_property(
                "sampler_type",
                unreal.MaterialSamplerType.SAMPLERTYPE_LINEAR_COLOR,
            )

        # Connect to material input pin
        if ue_pin:
            mel.connect_material_expressions(
                tex_node, "",       # from expression, from output name (RGB)
                material, ue_pin,  # to material property
            )

        node_y -= 300  # stack nodes vertically

    # Save
    unreal.EditorAssetLibrary.save_asset(
        f"{UE_MATERIAL_DEST}/M_{_sanitize_name(mat_name)}"
    )
    unreal.log(f"Material created/updated: M_{_sanitize_name(mat_name)}")


# ── Batch runner ──────────────────────────────────────────────────────────────

def import_all_from_folder(folder: str) -> None:
    """Process every .json file in *folder*."""
    if not os.path.isdir(folder):
        unreal.log_error(f"Folder not found: {folder}")
        return

    json_files = [
        os.path.join(folder, f)
        for f in os.listdir(folder)
        if f.lower().endswith(".json")
    ]

    if not json_files:
        unreal.log_warning(f"No .json files found in: {folder}")
        return

    unreal.log(f"Found {len(json_files)} material JSON file(s). Starting import…")
    for jf in json_files:
        unreal.log(f"  Processing: {os.path.basename(jf)}")
        import_material_from_json(jf)

    unreal.log("All materials imported.")


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import_all_from_folder(MATERIAL_JSON_FOLDER)
