# Blender without a screen, ffmpeg and Python: for GPU rendering on Kinesis. It starts the Blender
# Render app (app/): a page that takes a .blend and gives back the video.
# Published as kinesiscloud/blender on Docker Hub (.github/workflows/blender.yml).
FROM debian:bookworm-slim AS fetch
ARG BLENDER_VERSION=5.2.6
ARG BLENDER_SHA256=cb46b4a3f2cb033e4a1813d024ca5b184bd8738194e5aca8e6d313cd8a4cde4e
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl xz-utils
RUN set -e; f=blender-${BLENDER_VERSION}-linux-x64.tar.xz; \
    curl -fsSo /tmp/$f https://download.blender.org/release/Blender${BLENDER_VERSION%.*}/$f; \
    echo "${BLENDER_SHA256}  /tmp/$f" | sha256sum -c -; \
    mkdir -p /opt/blender; tar xJf /tmp/$f -C /opt/blender --strip-components=1

FROM python:3.12-slim-bookworm
ENV PYTHONUNBUFFERED=1
# The last line is what a GUI program needs to start without a screen.
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      ca-certificates curl ffmpeg xz-utils \
      libegl1 libgl1 libgomp1 libice6 libsm6 libvulkan1 libxfixes3 libxi6 libxkbcommon0 libxrender1 libxxf86vm1 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=fetch /opt/blender /opt/blender
RUN ln -s /opt/blender/blender /usr/local/bin/blender && blender --version && ffmpeg -version | head -1
COPY app /opt/render
WORKDIR /work
EXPOSE 8080
CMD ["python3", "/opt/render/server.py"]
