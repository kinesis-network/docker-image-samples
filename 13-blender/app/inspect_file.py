# Runs inside Blender with the uploaded file open: what the page shows before a render.
import json
import os
import sys

import bpy

out = sys.argv[sys.argv.index("--") + 1]
scene = bpy.context.scene
missing = []
for image in bpy.data.images:
    # A sequence's or a UDIM set's path names no single file, so only plain files are judged.
    if image.source == "FILE" and image.users and not image.packed_file and image.filepath:
        if not os.path.exists(bpy.path.abspath(image.filepath, library=image.library)):
            missing.append(bpy.path.basename(image.filepath.replace("\\", "/")))
missing += [bpy.path.basename(lib.filepath.replace("\\", "/")) for lib in bpy.data.libraries if not os.path.exists(bpy.path.abspath(lib.filepath))]
# Baked simulations and their like live beside the file and are not packed into it.
missing += [bpy.path.basename(c.filepath.replace("\\", "/")) for c in bpy.data.cache_files if not os.path.exists(bpy.path.abspath(c.filepath))]
info = {
    "start": scene.frame_start,
    "end": scene.frame_end,
    "step": scene.frame_step,
    "fps": scene.render.fps / scene.render.fps_base,
    "width": scene.render.resolution_x * scene.render.resolution_percentage // 100,
    "height": scene.render.resolution_y * scene.render.resolution_percentage // 100,
    "engine": scene.render.engine,
    "samples": scene.cycles.samples if hasattr(scene, "cycles") else 128,
    "camera": scene.camera is not None or any(m.camera for m in scene.timeline_markers),
    "missing": sorted(set(missing)),
}
with open(out, "w") as f:
    json.dump(info, f)
