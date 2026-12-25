# Blender for GPU rendering

`kinesiscloud/blender:<Blender version>-<build>` holds Blender (official Linux build), ffmpeg and Python 3.12.

## Blender Render

The image starts a web page on port 8080: upload a `.blend` (or a ZIP with the `.blend` and its textures), test one
frame, render the rest on the GPU, download the video or the frames. `RENDER_PASSWORD` is what people sign in with.

```sh
docker run --rm --gpus all -e NVIDIA_DRIVER_CAPABILITIES=all -e RENDER_PASSWORD=choose-one -v render:/work \
  -p 8080:8080 kinesiscloud/blender:5.2.6-2
```

The page signs in over HTTPS only, or on `localhost`. Files and frames are in `/work`; a render that was cut off goes
on from its last frame at the next start. It renders one file at a time, as PNG frames that become an H.264 video
without sound. Python scripts inside an uploaded file don't run.

Each thing the page does is an HTTP call, with `Authorization: Bearer <RENDER_PASSWORD>`:

```sh
curl -H "$AUTH" -T scene.blend "$APP/api/files?name=scene.blend"   # answers with its id and what is in it
curl -H "$AUTH" "$APP/api/files/<id>/render" \
  -d '{"start":1,"end":120,"width":1920,"height":1080,"samples":128,"engine":"FILE"}'   # or "CYCLES"
curl -H "$AUTH" "$APP/api/files/<id>"                               # state, done, total
curl -H "$AUTH" -o scene.mp4 "$APP/api/files/<id>/video.mp4"
```

## The command line

```sh
docker run --rm --gpus all -e NVIDIA_DRIVER_CAPABILITIES=all -v "$PWD:/work" kinesiscloud/blender:5.2.6-2 \
  blender -b scene.blend -E CYCLES -o //frame_#### -a -- --cycles-device CUDA
```

`OPTIX` is faster where the machine gives containers OptiX. A Windows PC that runs containers under WSL gives CUDA only.

To release a new version, change `BLENDER_VERSION` and `BLENDER_SHA256` in the Dockerfile and `TAG` in
`publish.sh`. A published tag is never overwritten.

Blender is free software under the GNU GPL, version 3 or later: the license is in `/opt/blender`, the source at
<https://projects.blender.org/blender/blender>. ffmpeg comes from Debian 12, with its source at <https://packages.debian.org>.
