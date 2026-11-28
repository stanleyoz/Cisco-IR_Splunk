#!/usr/bin/env bash
# Build + package iox-metergw for the IR1101.
#
# This is entirely a LOCAL, offline-of-the-router process (see
# docs/technical-manual.md §1.3): build the arm64 image, then archive it
# into an IOx-format tar. Shipping it to the router (scp + `app-hosting
# install`) is a separate, later step (deploy.sh / README.md).
#
# WHY THIS SCRIPT LOOKS LIKE THIS — read docs/technical-manual.md §3.3
# before changing it; this is the end of a long debugging trail, not the
# obvious way to do it:
#
# Modern `docker save` (this Docker version) unconditionally emits OCI
# image-layout tarballs, which the router's `Dockerd 18.03.0` (2018) can't
# read — AND separately, feeding ioxclient a raw docker-archive FILE (as
# opposed to a live image name) hits a genuine `ioxman` bug on this
# firmware where whatever sits at `manifest.json` position 0 is always
# reported "missing" and the whole install aborts, regardless of content
# (proved with three independent tests). Neither the OCI-format problem
# nor the position-0 bug could be fixed by packaging tricks.
#
# The fix: run an OLD Docker daemon in a container (docker:20.10-dind —
# predates OCI-by-default `save`), load our image into it, and point
# `ioxclient`'s IMAGE-NAME flow (not the buggy raw-file flow) at that old
# daemon instead of the host's modern one. `ioxclient` doesn't read
# $DOCKER_HOST — it reads `dockerconfig.server_uri` from
# ~/.ioxclientcfg.yaml, which this script updates directly. Also uses
# `ioxclient` 1.10.1.0 (matches this router's CAF version 1.10.0.1) — the
# default-installed 1.18.0.0 works fine for this flow too, but 1.10.1.0 is
# what was actually proven working end-to-end on this router.
set -euo pipefail
cd "$(dirname "$0")"

IMAGE_NAME=iox-metergw
IMAGE_TAG="${1:-0.1.0}"
OUT_DIR=out
WORK_DIR="${OUT_DIR}/.work"
OLD_DAEMON_PORT=12375
IOXCLIENT_OLD=${IOXCLIENT_OLD:-$HOME/ioxclient-1.10.1}   # see README.md "Toolchain" for how to get this

echo "== docker buildx build (linux/arm64) =="
docker buildx build --platform linux/arm64 -t "${IMAGE_NAME}:${IMAGE_TAG}" --load .

echo "== old dind daemon (classic-format save/load) =="
if ! docker ps --filter name=old-dind --filter status=running -q | grep -q .; then
  if docker ps -a --filter name=old-dind -q | grep -q .; then
    docker start old-dind
  else
    docker run -d --name old-dind --privileged \
      -p 127.0.0.1:${OLD_DAEMON_PORT}:2375 -e DOCKER_TLS_CERTDIR= docker:20.10-dind
  fi
  echo "waiting for old-dind to come up..."
  for i in $(seq 1 30); do
    docker -H tcp://127.0.0.1:${OLD_DAEMON_PORT} version >/dev/null 2>&1 && break
    sleep 2
  done
fi
docker -H tcp://127.0.0.1:${OLD_DAEMON_PORT} version >/dev/null

rm -rf "${OUT_DIR}"
mkdir -p "${WORK_DIR}"

echo "== transfer image into the old daemon (via a classic-format intermediate save) =="
# The host's modern `docker save` still emits OCI here, but skopeo can
# read OCI and write classic docker-archive, which the OLD daemon's
# `docker load` accepts fine — this step only needs to happen once per
# image content; the old daemon's OWN save (below) is what actually
# matters for the router.
docker save "${IMAGE_NAME}:${IMAGE_TAG}" -o "${WORK_DIR}/oci-save.tar"
skopeo copy \
  "oci-archive:${WORK_DIR}/oci-save.tar" \
  "docker-archive:${WORK_DIR}/legacy.tar:${IMAGE_NAME}:${IMAGE_TAG}"
docker -H tcp://127.0.0.1:${OLD_DAEMON_PORT} load -i "${WORK_DIR}/legacy.tar"

echo "== point ioxclient at the old daemon =="
python3 - "$HOME/.ioxclientcfg.yaml" <<'PYEOF'
import sys, re
path = sys.argv[1]
content = open(path).read()
content = re.sub(r"server_uri: .*", "server_uri: tcp://127.0.0.1:12375", content, count=1)
open(path, "w").write(content)
PYEOF

echo "== ioxclient docker package (image-name flow, old daemon) =="
mkdir -p "${WORK_DIR}/pkg"
"${IOXCLIENT_OLD}" docker package "${IMAGE_NAME}:${IMAGE_TAG}" "${WORK_DIR}/pkg" --name "${IMAGE_NAME}"

echo "== patch descriptor: cpuarch arm64 -> aarch64, resource profile, tidy name =="
python3 - "${WORK_DIR}/pkg/package.yaml" <<'PYEOF'
import sys, re
path = sys.argv[1]
content = open(path).read()
content = content.replace("cpuarch: arm64", "cpuarch: aarch64")
content = re.sub(r"  name: .*", f"  name: iox-metergw", content, count=1)
# ioxclient's default profile pick (e.g. c1.large) may not be supported on
# this platform ("platform does not support the specified profile type") —
# use an explicit custom profile instead, comfortably inside the ~862MB/
# ~1000-cpu-unit whole-device IOx budget (docs/PLAN.md §1).
#
# IMPORTANT: only touch the "profile: ..." line itself, inserting cpu/
# memory right after it. Do NOT swallow the surrounding "network:" block
# (interface-name: eth0, ...) with a broader regex — that block is
# REQUIRED; activate fails with "Network name cannot be None!" without
# it (hit this for real — see docs/technical-manual.md §5.2).
content = re.sub(
    r"    profile: \S+\n",
    "    profile: custom\n    cpu: \"400\"\n    memory: \"128\"\n",
    content, count=1,
)
open(path, "w").write(content)
PYEOF
new_hash=$(sha256sum "${WORK_DIR}/pkg/package.yaml" | awk '{print $1}')

echo "== unpack envelope, refresh package.mf's package.yaml checksum, repack (ustar) =="
mkdir -p "${WORK_DIR}/envelope"
tar xf "${WORK_DIR}/pkg/${IMAGE_NAME}.tar" -C "${WORK_DIR}/envelope"
cp "${WORK_DIR}/pkg/package.yaml" "${WORK_DIR}/envelope/package.yaml"
sed -i "s/^SHA256(package.yaml)=.*/SHA256(package.yaml)= ${new_hash}/" "${WORK_DIR}/envelope/package.mf"

tar --format=ustar -cf "${OUT_DIR}/${IMAGE_NAME}.tar" \
  -C "${WORK_DIR}/envelope" \
  package.yaml artifacts.mf .package.metadata package.mf artifacts.tar.gz envelope_package.tar.gz

cp "${WORK_DIR}/pkg/package.yaml" "${OUT_DIR}/package.yaml"
rm -rf "${WORK_DIR}"

echo
echo "Package produced: ${OUT_DIR}/${IMAGE_NAME}.tar"
echo "cpuarch: $(grep cpuarch "${OUT_DIR}/package.yaml")"
echo "resources: $(grep -A2 'resources:' "${OUT_DIR}/package.yaml")"
