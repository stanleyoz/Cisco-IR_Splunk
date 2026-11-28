# iox-metergw — Modbus TCP -> MQTT -> Splunk gateway for the IR1101.
#
# Built for linux/arm64 only (the IR1101's IOx runtime is ARM64v8 — see
# docs/PLAN.md §1). Build with:
#   docker buildx build --platform linux/arm64 -t iox-metergw:0.1.0 --load .
# (see build.sh, which also runs the ioxclient packaging step.)
#
# Kept slim deliberately: the whole IOx app budget on this hardware is
# ~862MB RAM / ~1 vCPU shared across everything (docs/PLAN.md §1 table).
#
# alpine, not slim-bookworm: the router's `app-hosting install` extractor
# rejected slim-bookworm's ~100MB base-OS layer outright ("Mandatory layer
# ...tar is missing!" — consistently the single largest layer, independent
# of duplication or ordering; see docs/technical-manual.md §2.2) — looks
# like a hard per-layer size ceiling in that minimal extractor. Alpine's
# base layer is a few MB, comfortably under whatever that limit is.

FROM python:3.12-alpine

WORKDIR /app

COPY requirements.txt .
# gcc/musl-dev only needed transiently to build any C-extension deps (none
# of pymodbus/paho-mqtt/requests need one today, but keep this robust
# rather than assume) — removed in the same layer so they don't bloat the
# image.
RUN apk add --no-cache --virtual .build-deps gcc musl-dev \
    && pip install --no-cache-dir -r requirements.txt \
    && apk del .build-deps

COPY app/ .

# Values here are Phase 1 bench defaults (see app/config.py); overridden at
# `app-hosting install`/`app-hosting appid metergw` time via env, not baked
# into new image builds per environment.
ENV PYTHONUNBUFFERED=1

ENTRYPOINT ["python3", "main.py"]
