## 12-buildargs

Exercises the Dockerfile `ARG` keyword with a small HTTP server.

| ARG               | Default                               | Effect                                   |
|-------------------|---------------------------------------|------------------------------------------|
| `BASE_IMAGE`      | `python:3.13-alpine`                  | Image used in the `FROM` line            |
| `LANDING_MESSAGE` | `Hello from the default landing page` | Text baked into the landing page at build |

Both values are written to files during the build and exported as `ENV`, so the
landing page shows where each value came from.

```sh
# defaults
docker build -t 12-buildargs .

# override both
docker build -t 12-buildargs \
  --build-arg BASE_IMAGE=python:3.12-slim \
  --build-arg LANDING_MESSAGE="Hello from build args" .

docker run --rm -p 80:8888 -e PORT=8888 12-buildargs
curl localhost/
curl localhost/healthz
```
