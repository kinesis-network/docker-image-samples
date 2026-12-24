# Blender for GPU rendering

`ghcr.io/kinesis-network/blender:<Blender version>-<build>` holds Blender (official Linux build), ffmpeg and Python 3.12.
It has no screen: it renders from the command line.

```sh
docker run --rm --gpus all -e NVIDIA_DRIVER_CAPABILITIES=all -v "$PWD:/work" ghcr.io/kinesis-network/blender:5.2.6-1 \
  blender -b scene.blend -E CYCLES -o //frame_#### -a -- --cycles-device CUDA
```

`OPTIX` is faster where the machine gives containers OptiX. A Windows PC that runs containers under WSL gives CUDA only.

To release a new version, change `BLENDER_VERSION` and `BLENDER_SHA256` in the Dockerfile and `TAG` in
`publish.sh`. A published tag is never overwritten.

Blender is free software under the GNU GPL, version 3 or later: the license is in `/opt/blender`, the source at
<https://projects.blender.org/blender/blender>. ffmpeg comes from Debian 12, with its source at <https://packages.debian.org>.
