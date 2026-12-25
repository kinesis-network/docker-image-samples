# Runs inside Blender with the uploaded file open: sets what the page chose and renders the frames
# as PNG, one file each, so a render that was cut off goes on where it stopped.
import json
import sys

import bpy

with open(sys.argv[sys.argv.index("--") + 1]) as f:
    job = json.load(f)
scene = bpy.context.scene
render = scene.render
scene.frame_start, scene.frame_end, scene.frame_step = job["start"], job["end"], job["step"]
render.resolution_x, render.resolution_y, render.resolution_percentage = job["width"], job["height"], 100
if job["engine"] == "CYCLES" and render.engine != "CYCLES":
    render.engine = "CYCLES"
    scene.cycles.use_denoising = True

if render.engine == "CYCLES":
    scene.cycles.samples = job["samples"]
    prefs = bpy.context.preferences.addons["cycles"].preferences
    for kind in ("OPTIX", "CUDA"):
        gpus = [d for d in prefs.get_devices_for_type(kind) if d.type == kind]
        if gpus:
            prefs.compute_device_type = kind
            for device in prefs.devices:
                device.use = device.type == kind
            scene.cycles.device = "GPU"
            print(f"RENDER_ON {', '.join(d.name for d in gpus)} ({kind})", flush=True)
            break
    else:
        scene.cycles.device = "CPU"
        print("RENDER_ON CPU", flush=True)

settings = render.image_settings
if hasattr(settings, "media_type"):
    settings.media_type = "IMAGE"
settings.file_format = "PNG"
settings.color_mode = "RGB"
settings.color_depth = "8"
# Keeps the scene in memory between frames: 14 s instead of 21 s for six frames of the Classroom demo.
render.use_persistent_data = job["keep"]
render.use_overwrite = False
render.use_placeholder = False
render.use_file_extension = True
render.filepath = job["frames"] + "/f_######"
bpy.ops.render.render(animation=True)
