"""
material_utils.py – Inspect Blender material node trees and produce data
suitable for Unreal Engine import.

Key responsibilities
--------------------
1. Walk Principled BSDF node trees and extract per-slot texture information.
2. Map Blender node types to Unreal Engine Material node equivalents.
3. Serialize the result as a JSON file the UE companion script can consume.
4. Flip normal-map green channels (OpenGL → DirectX convention) using Pillow.
"""

import os
import json
import math
import bpy

# PIL / Pillow is an optional dependency.  Warn gracefully if absent.
try:
    from PIL import Image as PILImage
    HAS_PIL = True
except ImportError:
    HAS_PIL = False


# ── Blender-node → UE-node type mapping ──────────────────────────────────────

NODE_TYPE_MAP: dict[str, str] = {
    "ShaderNodeTexImage":       "TextureSample",
    "ShaderNodeInvert":         "OneMinus",
    "ShaderNodeSeparateColor":  "ComponentMask",
    "ShaderNodeSeparateRGB":    "ComponentMask",
    "ShaderNodeCombineColor":   "AppendVector",
    "ShaderNodeCombineRGB":     "AppendVector",
    "ShaderNodeMixRGB":         "Lerp",          # refined per blend_type below
    "ShaderNodeMix":            "Lerp",
    "ShaderNodeMath":           "MathNode",      # refined per operation below
    "ShaderNodeGamma":          "Power",
    "ShaderNodeValue":          "Constant",
    "ShaderNodeRGB":            "Constant3Vector",
    "ShaderNodeMapping":        "TexCoord+Transform",
    "ShaderNodeNormalMap":      "NormalMap",
    "ShaderNodeBsdfPrincipled": "MakeMaterialAttributes",
    "ShaderNodeOutputMaterial": "MaterialOutput",
    "ShaderNodeUVMap":          "TextureCoordinate",
    "ShaderNodeTexCoord":       "TextureCoordinate",
    "ShaderNodeFresnel":        "Fresnel",
    "ShaderNodeLayerWeight":    "Fresnel",
    "ShaderNodeLightPath":      "Constant",
    "ShaderNodeMixShader":      "Lerp",
    "ShaderNodeAddShader":      "Add",
    "ShaderNodeEmission":       "MakeMaterialAttributes",
    "ShaderNodeBump":           "BumpOffset",
    "ShaderNodeHueSaturation":  "DesaturationOrHSV",
    "ShaderNodeBrightContrast": "Multiply+Add",
    "ShaderNodeClamp":          "Clamp",
    "ShaderNodeMapRange":       "LinearInterpolate",
    "ShaderNodeBlackbody":      "Constant3Vector",
    "ShaderNodeWavelength":     "Constant3Vector",
}

# MixRGB blend-type refinement
MIXRGB_BLEND_MAP: dict[str, str] = {
    "MULTIPLY": "Multiply",
    "ADD":      "Add",
    "MIX":      "Lerp",
    "SUBTRACT": "Subtract",
    "DIVIDE":   "Divide",
    "SCREEN":   "ScreenBlend",
    "OVERLAY":  "OverlayBlend",
    "DARKEN":   "Min",
    "LIGHTEN":  "Max",
}

# ShaderNodeMath operation refinement
MATH_OP_MAP: dict[str, str] = {
    "MULTIPLY":     "Multiply",
    "ADD":          "Add",
    "POWER":        "Power",
    "SQRT":         "SquareRoot",
    "ABSOLUTE":     "Abs",
    "CLAMP":        "Clamp",
    "SUBTRACT":     "Subtract",
    "DIVIDE":       "Divide",
    "MAXIMUM":      "Max",
    "MINIMUM":      "Min",
    "SINE":         "Sine",
    "COSINE":       "Cosine",
    "FLOOR":        "Floor",
    "CEIL":         "Ceil",
    "ROUND":        "Round",
    "MODULO":       "Fmod",
    "LESS_THAN":    "If",
    "GREATER_THAN": "If",
    "SIGN":         "Sign",
    "LOGARITHM":    "Logarithm10",
    "PINGPONG":     "PingPong",
    "SNAP":         "Floor",
}


# ── Low-level node-tree walkers ───────────────────────────────────────────────

def get_principled_bsdf(material: bpy.types.Material):
    """Return the Principled BSDF node in *material*, or None."""
    if not material or not material.use_nodes:
        return None
    for node in material.node_tree.nodes:
        if node.type == "BSDF_PRINCIPLED":
            return node
    return None


def _upstream_image(socket) -> tuple | None:
    """
    Walk upstream from *socket* looking for a ShaderNodeTexImage.
    Returns (bpy.types.Image, node) or None.
    Handles one level of indirection through a NormalMap node.
    """
    if socket is None or not socket.is_linked:
        return None

    link = socket.links[0]
    node = link.from_node

    if node.bl_idname == "ShaderNodeTexImage":
        return (node.image, node)

    # NormalMap node: follow its Color input
    if node.bl_idname == "ShaderNodeNormalMap":
        color_socket = node.inputs.get("Color")
        if color_socket and color_socket.is_linked:
            return _upstream_image(color_socket)

    # Invert / gamma / mix with only one texture upstream
    for inp in node.inputs:
        if inp.is_linked:
            result = _upstream_image(inp)
            if result:
                return result

    return None


def get_texture_for_slot(principled_node, slot_name: str) -> tuple | None:
    """
    Walk upstream from *slot_name* input of *principled_node*.
    Returns (bpy.types.Image, bl_idname_path_str) or None.

    For the 'Normal' slot the function automatically pierces through the
    NormalMap node that Blender requires.
    """
    if principled_node is None:
        return None

    socket = principled_node.inputs.get(slot_name)
    if socket is None:
        return None

    result = _upstream_image(socket)
    if result is None:
        return None

    image, tex_node = result
    return (image, tex_node.bl_idname)


# ── Material texture extraction ───────────────────────────────────────────────

# Slots that must be treated as linear (non-colour) data in UE
_LINEAR_SLOTS = {"metallic", "roughness", "normal", "ao", "alpha"}

# Slots where the green channel must be flipped for DirectX convention
_NEEDS_GREEN_FLIP = {"normal"}


def extract_material_textures(material: bpy.types.Material) -> dict:
    """
    Return a dict describing the textures used by *material*.

    Keys: base_color, metallic, roughness, normal, ao, emission, alpha
    Each value: {"image": <bpy.types.Image|None>, "is_linear": bool, "invert_green": bool}
    """
    principled = get_principled_bsdf(material)

    slot_map = {
        "base_color": "Base Color",
        "metallic":   "Metallic",
        "roughness":  "Roughness",
        "normal":     "Normal",
        "emission":   "Emission Color",
        "alpha":      "Alpha",
    }

    result: dict = {}
    for key, input_name in slot_map.items():
        tex_result = get_texture_for_slot(principled, input_name) if principled else None
        image = tex_result[0] if tex_result else None
        result[key] = {
            "image":        image,
            "is_linear":    key in _LINEAR_SLOTS,
            "invert_green": key in _NEEDS_GREEN_FLIP,
        }

    # AO is rarely wired into Principled directly; check the node tree for
    # an AmbientOcclusion node or a texture labeled "ao" / "AO" / "_occlusion"
    result["ao"] = {
        "image":        _find_ao_texture(material),
        "is_linear":    True,
        "invert_green": False,
    }

    return result


def _find_ao_texture(material: bpy.types.Material):
    """Heuristic search for an AO texture in *material*'s node tree."""
    if not material or not material.use_nodes:
        return None
    for node in material.node_tree.nodes:
        if node.bl_idname != "ShaderNodeTexImage":
            continue
        img = node.image
        if img is None:
            continue
        name_lower = img.name.lower()
        if any(tag in name_lower for tag in ("ao", "ambient_occlusion", "occlusion", "_occ")):
            return img
    return None


# ── Node-tree analyser ────────────────────────────────────────────────────────

def _ue_type_for_node(node) -> str:
    """Map a Blender node to its Unreal Engine equivalent label."""
    bl_type = node.bl_idname
    ue_type = NODE_TYPE_MAP.get(bl_type, bl_type)

    # Refine MixRGB / Mix
    if bl_type in ("ShaderNodeMixRGB", "ShaderNodeMix"):
        blend = getattr(node, "blend_type", "MIX")
        ue_type = MIXRGB_BLEND_MAP.get(blend, "Lerp")

    # Refine Math
    if bl_type == "ShaderNodeMath":
        op = getattr(node, "operation", "ADD")
        ue_type = MATH_OP_MAP.get(op, "MathNode")

    return ue_type


def analyze_node_tree(material: bpy.types.Material) -> list[dict]:
    """
    Walk the node tree of *material* and return a list of node descriptors,
    each suitable for JSON serialisation and UE Material node reconstruction.
    """
    if not material or not material.use_nodes:
        return []

    descriptors: list[dict] = []

    for node in material.node_tree.nodes:
        desc: dict = {
            "name":       node.name,
            "bl_type":    node.bl_idname,
            "ue_type":    _ue_type_for_node(node),
            "location":   [round(node.location.x, 1), round(node.location.y, 1)],
            "inputs":     [],
            "outputs":    [],
            "image_path": None,
        }

        # Image path for texture nodes
        if node.bl_idname == "ShaderNodeTexImage" and node.image:
            try:
                desc["image_path"] = bpy.path.abspath(node.image.filepath)
            except Exception:
                desc["image_path"] = node.image.name

        # Scalar / colour default values for inputs
        for inp in node.inputs:
            link_target = inp.links[0].from_node.name if inp.is_linked else None
            val = None
            if not inp.is_linked:
                try:
                    if hasattr(inp, "default_value"):
                        dv = inp.default_value
                        val = list(dv) if hasattr(dv, "__iter__") else float(dv)
                except Exception:
                    pass
            desc["inputs"].append({
                "name":        inp.name,
                "linked_from": link_target,
                "default":     val,
            })

        for out in node.outputs:
            link_targets = [l.to_node.name for l in out.links]
            desc["outputs"].append({
                "name":        out.name,
                "linked_to":   link_targets,
            })

        descriptors.append(desc)

    return descriptors


# ── JSON export ───────────────────────────────────────────────────────────────

def export_material_json(material: bpy.types.Material, export_path: str) -> tuple[bool, str]:
    """
    Write *material* as a JSON file in *export_path*.
    Returns (success, filepath_or_error_message).
    """
    if not material:
        return False, "export_material_json: material is None"

    os.makedirs(export_path, exist_ok=True)

    safe_name = bpy.path.clean_name(material.name)
    filepath = os.path.join(export_path, f"{safe_name}.json")

    textures = extract_material_textures(material)
    nodes    = analyze_node_tree(material)

    # Build a serialisable texture dict (Images → file paths)
    tex_out: dict = {}
    for slot, info in textures.items():
        image: bpy.types.Image | None = info["image"]
        path = ""
        if image:
            try:
                path = bpy.path.abspath(image.filepath)
            except Exception:
                path = image.name
        tex_out[slot] = {
            "file_path":    path,
            "image_name":   image.name if image else "",
            "is_linear":    info["is_linear"],
            "invert_green": info["invert_green"],
        }

    payload = {
        "material_name": material.name,
        "textures":      tex_out,
        "node_tree":     nodes,
    }

    try:
        with open(filepath, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, indent=2)
        return True, filepath
    except Exception as exc:
        return False, str(exc)


# ── Normal map green-channel flip ─────────────────────────────────────────────

def flip_normal_green_channel(image_path: str, output_path: str) -> tuple[bool, str]:
    """
    Load the image at *image_path*, invert the green channel, and save to
    *output_path* (may be the same path for in-place replacement).

    Requires Pillow.  Returns (success, message).
    """
    if not HAS_PIL:
        return (
            False,
            "Pillow (PIL) is not installed.  Run: python -m pip install Pillow\n"
            "Texture flip skipped.",
        )

    try:
        img = PILImage.open(image_path).convert("RGBA")
        r, g, b, a = img.split()
        # Invert green channel: new_g = 255 - g
        g_inv = g.point(lambda p: 255 - p)
        flipped = PILImage.merge("RGBA", (r, g_inv, b, a))
        os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
        flipped.save(output_path)
        return True, output_path
    except Exception as exc:
        return False, f"flip_normal_green_channel failed: {exc}"
