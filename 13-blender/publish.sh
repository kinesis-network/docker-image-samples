#!/usr/bin/env bash
# Builds the image and publishes it, from .github/workflows/blender.yml.
set -euo pipefail
IMAGE=ghcr.io/kinesis-network/blender
# <Blender version>-<build>; a published tag is never overwritten.
TAG=5.2.6-1

echo "$GH_TOKEN" | docker login ghcr.io -u "$GITHUB_ACTOR" --password-stdin
if docker buildx imagetools inspect "$IMAGE:$TAG" >/dev/null 2>&1; then
  echo "$IMAGE:$TAG exists: raise TAG in $0 to publish a change"
  exit 0
fi
docker buildx create --use --name blender >/dev/null
# zstd: Docker unpacks it several times faster than gzip.
docker buildx build "$(dirname "$0")" --platform linux/amd64 --provenance=false \
  --label "org.opencontainers.image.source=https://github.com/$GITHUB_REPOSITORY" \
  --label "org.opencontainers.image.description=Blender, ffmpeg and Python for GPU rendering" \
  --label "org.opencontainers.image.licenses=GPL-3.0-or-later" \
  --output "type=image,name=$IMAGE:$TAG,push=true,oci-mediatypes=true,compression=zstd,compression-level=12,force-compression=true"
docker buildx imagetools inspect --raw "$IMAGE:$TAG" | jq -c '[.layers[].size / 1e6 | floor]'
