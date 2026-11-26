#!/bin/sh
# Run one tool of the pinned image on the checkout, for quick development (RTL simulation, synthesis checks).
# usage: chip/examples/moe_tile/dc.sh iverilog -g2012 -o /tmp/x.vvp ...   (the repo root is /ws in the container)
# Files you write in /tmp are NOT visible to the container; write build products under the repo (for example build/dev/).
IMG=hpretl/iic-osic-tools@sha256:bc8a36ad88a3c9a8edf24cb4fa97141aaa570e1243be50b28eb90f980498e380
ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
exec docker run --rm --user "$(id -u):$(id -g)" -e IIC_OSIC_TOOLS_QUIET=1 -v "$ROOT:/ws" -w /ws "$IMG" --skip "$@"
