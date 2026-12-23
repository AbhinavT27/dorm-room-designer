#!/usr/bin/env bash
# Build download/dorm-room-designer.zip for the Claude app upload.
# The folder inside must be named exactly "dorm-room-designer" (= the skill name).
set -euo pipefail
cd "$(dirname "$0")/.."
rm -rf dist download/dorm-room-designer.zip && mkdir -p dist/stage/dorm-room-designer download
cp -r SKILL.md LICENSE README.md scripts samples references dist/stage/dorm-room-designer/
find dist/stage -name '__pycache__' -prune -exec rm -rf {} +
(cd dist/stage && zip -qr ../../download/dorm-room-designer.zip dorm-room-designer)
rm -rf dist
echo "built download/dorm-room-designer.zip"
