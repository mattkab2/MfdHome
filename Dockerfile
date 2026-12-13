# Standalone mfdhome image, built from this source tree: Home Assistant in
# plain Docker, or a separate host. Mounts, variables and options:
# docs/running.md, "Standalone image". (The Home Assistant add-on builds
# addon/Dockerfile instead.)
ARG BUILD_FROM=ghcr.io/home-assistant/base-python:3.14-alpine3.24
FROM ${BUILD_FROM}

RUN apk add --no-cache git openssh-client

COPY pyproject.toml poetry.lock README.md LICENSE /opt/mfdhome/
COPY src /opt/mfdhome/src
COPY examples /opt/mfdhome/examples
COPY docker/install.sh /opt/mfdhome/docker/install.sh
RUN /opt/mfdhome/docker/install.sh

ENV PATH="/opt/venv/bin:${PATH}"
EXPOSE 8099
# with-contenv: s6 (the base image's init) gives the command the container's
# environment (HA_URL/HA_TOKEN here, SUPERVISOR_TOKEN in an add-on) only through it.
CMD ["/usr/bin/with-contenv", "mfdhome", "addon"]
