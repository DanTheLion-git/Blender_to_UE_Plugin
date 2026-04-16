# Blender to Unreal Engine Exporter

A production-quality Blender addon that handles everything needed to get
assets from Blender 4.x into Unreal Engine 5 correctly — including FBX
settings, scale, bone axes, normal maps, texture packing, and a companion
UE Python script for material import.

---

## Table of Contents

1. [Installation](#installation)
2. [Quick-Start Workflow](#quick-start-workflow)
3. [Panel Reference](#panel-reference)
4. [FBX Issues Solved](#fbx-issues-solved)
5. [Normal Map Green Channel Flip](#normal-map-green-channel-flip)
6. [ORM Texture Packing](#orm-texture-packing)
7. [Material JSON Format](#material-json-format)
8. [UE Companion Script](#ue-companion-script)
9. [Optional: Install Pillow](#optional-install-pillow)

---

## Installation

1. **Zip the addon folder** — zip only the `blender_ue_exporter/` directory
   (the folder that contains `__init__.py`).  Do **not** zip the outer
   `Blender_to_UE_Plugin/` wrapper.

   ```
   blender_ue_exporter/
   ├── __init__.py
   ├── properties.py
   ├── mesh_utils.py
   ├── material_utils.py
   ├── export_utils.py
   ├── operators.py
   └── panels.py
   ```

2. Open Blender → **Edit → Preferences → Add-ons → Install…**
3. Select the zip file.
4. Enable the addon: search for *"Blender to Unreal Engine Exporter"* and
   tick the checkbox.
5. Open the **3D Viewport → Sidebar (N key) → UE Export** tab.

---

## Quick-Start Workflow

### Static Mesh

1. Select your mesh object(s).
2. Set **Export Path** to a folder on disk.
3. Set **Export Type** → *Static Mesh*.
4. Click **Validate** to catch any issues.
5. Click **Prepare Mesh** to apply transforms, auto-smooth, and triangulate.
6. Click **EXPORT → UE**.
7. In Unreal Engine: *Content Browser → Import* the `.fbx` file.

### Skeletal Character

1. Select the mesh **and** the armature (or just the mesh — the addon will
   find the armature via its Armature modifier).
2. Set **Export Type** → *Skeletal Mesh*.
3. Make sure the armature is at the origin with scale = 1 and rotation = 0
   (use *Apply Transforms* or apply manually).
4. Click **Validate**, then **Prepare Mesh**, then **EXPORT → UE**.
5. In UE: import the `.fbx` as a *Skeletal Mesh* and point it at a Skeleton
   asset.

### Animation Only

1. Select the armature (and optionally the mesh).
2. Set **Export Type** → *Animation Only*.
3. Choose *All Actions* or *Active Action Only*.
4. Export and import into UE, selecting the existing Skeleton.

---

## Panel Reference

### Export Path
| Control | Description |
|---------|-------------|
| Path field | Absolute or relative (`//`) path to the destination folder |
| Browse button | Opens a directory browser |

### Export Type
| Option | Description |
|--------|-------------|
| Static Mesh | No armature/animation data exported |
| Skeletal Mesh | Mesh + armature; optionally bakes animations |
| Animation Only | Only animation curves (no mesh geometry) |

### Mesh Preparation
| Setting | Default | Description |
|---------|---------|-------------|
| Apply Transforms | ✓ | Bake scale/rotation/location into vertex data |
| Triangulate | ✓ | Add Triangulate modifier so UE receives tris, not n-gons |
| Auto Smooth | ✓ | Enable custom split normals |
| Smooth Angle | 30° | Crease angle; faces below this threshold share a normal |

### Animation
| Setting | Default | Description |
|---------|---------|-------------|
| Export Animations | ✓ | Bake animation data into the FBX |
| All Actions | ✓ | Include every action in the blend file |
| Active Action Only | ✗ | Only export the currently active NLA / action |

### Textures & Materials
| Setting | Default | Description |
|---------|---------|-------------|
| Export Textures | ✓ | Copy textures to `<export_path>/Textures/` |
| Flip Normal Green | ✓ | Invert G channel for DirectX convention (see below) |
| Pack ORM | ✗ | Combine AO+Roughness+Metallic into one texture (see below) |
| Generate Material JSON | ✓ | Write a `.json` for the UE companion script |
| Flip Active Normal Map | — | Standalone button: flip the normal map of the active material right now |

### FBX Smoothing
| Option | Description |
|--------|-------------|
| Face | Per-face smoothing groups — most reliable for UE (default) |
| Edge | Edge-split method |
| Off | No smoothing data written |

### Action Buttons
| Button | Description |
|--------|-------------|
| Validate | Run pre-flight checks (path, selection, armature, transforms) |
| Prepare Mesh | Apply all mesh-prep steps without exporting |
| EXPORT → UE | Run the full pipeline |

---

## FBX Issues Solved

### 1. Scale (Blender metres → UE centimetres)
Blender works in metres; UE works in centimetres.  The exporter sets:
```python
apply_unit_scale    = True
apply_scale_options = "FBX_SCALE_ALL"
```
This bakes the 100× scale difference into the FBX so assets appear at the
correct size in UE without manual rescaling.

### 2. Axis Convention
Blender uses Z-up; UE uses Y-up (Z-forward).  The exporter sets:
```python
axis_forward = "-Z"
axis_up      = "Y"
```

### 3. Bone Axes for Skeletal Mesh
Incorrect bone axes cause twisted limbs in UE.  The exporter always uses:
```python
primary_bone_axis   = "Y"
secondary_bone_axis = "X"
add_leaf_bones      = False   # leaf bones confuse UE's skeleton
use_armature_deform_only = True
```

### 4. Normals
Enabling Auto Smooth before export ensures that hard edges are preserved
correctly.  The exporter recalculates outward-facing normals and sets
`mesh_smooth_type = "FACE"` (most reliable) in the FBX.

Tangent / binormal data (`use_tspace = True`) is exported so normal maps
work correctly in UE.

### 5. Transforms
All scale/rotation/location is applied to the mesh before export.  This
prevents the "imported at wrong size / twisted" issues that occur when UE
reads non-identity transforms from FBX.

---

## Normal Map Green Channel Flip

Blender stores normal maps in **OpenGL convention**: the green (Y) channel
points upward (`Y+`).

Unreal Engine uses **DirectX convention**: the green channel points downward
(`Y−`).

If you use a Blender-baked normal map directly in UE without flipping it, the
lighting will appear inverted on surfaces.

**The addon fixes this by:**
- Automatically detecting normal map textures (textures plugged into the
  Normal socket of a Principled BSDF through a Normal Map node).
- Inverting the green channel of each normal map using Pillow before saving
  it to the export folder.
- Leaving the original texture in Blender unchanged.

You can also flip any normal map immediately using the
**"Flip Active Normal Map"** button.

> **Requires Pillow** — see [Optional: Install Pillow](#optional-install-pillow).
> Without Pillow the flip is skipped and a warning is shown.

---

## ORM Texture Packing

Unreal Engine recommends storing Ambient Occlusion, Roughness, and Metallic
in a single RGB texture to reduce texture memory and sample counts:

| Channel | Data |
|---------|------|
| R (red) | Ambient Occlusion |
| G (green) | Roughness |
| B (blue) | Metallic |

Enable **Pack ORM** in the Textures section.  The addon will:
1. Locate the AO, Roughness, and Metallic textures from the material node tree.
2. Extract the appropriate channel from each image.
3. Combine them into a single `MaterialName_ORM.png` file in the Textures folder.

> **Requires Pillow.**  Missing channels are filled with black (0).

In UE, use a single Texture Sample node for the ORM map and connect:
- R → Ambient Occlusion (or multiply into Base Color)
- G → Roughness
- B → Metallic

---

## Material JSON Format

When **Generate Material JSON** is enabled, the addon writes a
`MaterialName.json` to `<export_path>/Materials/`.

Example structure:
```json
{
  "material_name": "M_RockWall",
  "textures": {
    "base_color": {
      "file_path": "C:/Export/Textures/T_RockWall_D.png",
      "image_name": "T_RockWall_D",
      "is_linear": false,
      "invert_green": false
    },
    "roughness": {
      "file_path": "C:/Export/Textures/T_RockWall_R.png",
      "image_name": "T_RockWall_R",
      "is_linear": true,
      "invert_green": false
    },
    "normal": {
      "file_path": "C:/Export/Textures/T_RockWall_N.png",
      "image_name": "T_RockWall_N",
      "is_linear": true,
      "invert_green": true
    },
    ...
  },
  "node_tree": [
    {
      "name": "Principled BSDF",
      "bl_type": "ShaderNodeBsdfPrincipled",
      "ue_type": "MakeMaterialAttributes",
      "location": [-200.0, 0.0],
      "inputs": [...],
      "outputs": [...],
      "image_path": null
    },
    ...
  ]
}
```

The `is_linear` flag tells the UE companion script to disable sRGB on the
imported texture.  The `node_tree` array contains a full description of every
Blender shader node, with its equivalent UE expression type (`ue_type`), for
advanced material reconstruction.

---

## UE Companion Script

`ue_companion/import_material.py` is a standalone Python script designed to
run **inside Unreal Engine's Python environment**:

```
Unreal Editor → Edit → Execute Python Script → select import_material.py
```

### What it does
1. Reads every `.json` file in `MATERIAL_JSON_FOLDER`.
2. For each material:
   - Imports each referenced texture into `UE_TEXTURE_DEST`, setting
     `sRGB = False` on linear textures (roughness, metallic, normal, AO).
   - Creates (or reuses) a `M_MaterialName` asset in `UE_MATERIAL_DEST`.
   - Adds `TextureSample` nodes and connects them to the correct material
     input pins (Base Color, Metallic, Roughness, Normal, Emissive, Opacity).
3. Saves all assets.

### Configuration
Edit the CONFIG block at the top of the script before running:

```python
MATERIAL_JSON_FOLDER = "C:/ExportedAssets/Materials"
TEXTURE_FOLDER       = "C:/ExportedAssets/Textures"
UE_MATERIAL_DEST     = "/Game/Materials"
UE_TEXTURE_DEST      = "/Game/Textures"
```

### UE Python dependencies
The script uses standard UE Python APIs:
- `unreal.AssetToolsHelpers`
- `unreal.EditorAssetLibrary`
- `unreal.MaterialEditingLibrary`
- `unreal.AssetImportTask`

These are available in UE 4.26+ and UE 5.x.  Enable the **Python Editor
Script Plugin** in your project's Plugins settings.

---

## Optional: Install Pillow

The **green channel flip** and **ORM packing** features require
[Pillow](https://pillow.readthedocs.io/).  Blender ships with its own Python,
so you must install Pillow into Blender's Python:

### Windows
```bat
cd "C:\Program Files\Blender Foundation\Blender 4.x\4.x\python\bin"
python.exe -m pip install Pillow
```

### macOS / Linux
```bash
/path/to/blender/4.x/python/bin/python3.xx -m pip install Pillow
```

Replace `4.x` and `3.xx` with your actual Blender/Python version numbers.

If Pillow is not installed the addon will still work — normal map flipping
and ORM packing are simply skipped with a warning in the status bar.

---

## Changelog

### v1.0.0
- Initial release
- Static mesh, skeletal mesh, animation-only export
- Auto-smooth, triangulate, apply-transforms preparation
- Normal map green channel flip (OpenGL → DirectX)
- ORM texture packing
- Material JSON generation
- UE companion import script
