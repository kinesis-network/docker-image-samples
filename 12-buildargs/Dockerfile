# Build-time arguments:
#   BASE_IMAGE      base image for the FROM line (must be declared before FROM)
#   LANDING_MESSAGE text shown on the landing page
#
#   docker build -t 12-buildargs .
#   docker build -t 12-buildargs --build-arg BASE_IMAGE=python:3.12-slim --build-arg LANDING_MESSAGE="Hello from build args" .

ARG BASE_IMAGE=python:3.13-alpine
FROM ${BASE_IMAGE}

# ARGs declared before FROM are out of scope after it; redeclare to use them below.
ARG BASE_IMAGE
ARG LANDING_MESSAGE="Hello from the default landing page"

WORKDIR /app

# Bake the values into the image two ways: as a file written at build time
# and as ENV so the running container can also read them.
RUN printf '%s\n' "${LANDING_MESSAGE}" > landing.txt && \
    printf '%s\n' "${BASE_IMAGE}" > base_image.txt
ENV BASE_IMAGE=${BASE_IMAGE}
ENV LANDING_MESSAGE=${LANDING_MESSAGE}

COPY main.py ./
CMD ["python", "main.py"]
