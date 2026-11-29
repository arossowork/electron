#!/bin/sh
# Select the KiCad 3D models that go into the worker image (deploy/images/worker.Dockerfile, build arg WITH_3D_MODELS).
#   prune-3dmodels.sh MODE SRC DEST [LIST [MAX_KB]]
# MODE  none    nothing is copied (the GLB shows the bare board)
#       all     everything in SRC (about 3.3 GB: the whole kicad-packages3d package)
#       common  the folders named in LIST (deploy/images/3dmodels-common.txt, one `<name>` per line for `<name>.3dshapes`,
#               # comments), and in them the files of at most MAX_KB kilobytes (default 600): the 40-pin headers and the
#               big connectors and packages are a third of the size
# `kicad-cli pcb export glb` reads STEP only (KiCad 10 ships no VRML), so only .step/.stp/.stpz files are kept.
# A model that is missing makes kicad-cli print `file not found` for that part and carry on (bare part in the GLB).
set -eu
mode=${1:?mode: none|all|common}
src=${2:?source folder (.../3dmodels)}
dest=${3:?destination folder}
list=${4:-}
max_kb=${5:-600}

mkdir -p "$dest"
case "$mode" in
  none) ;;
  all) tar -C "$src" -cf - . | tar -C "$dest" -xf - ;;
  common)
    [ -f "$list" ] || { echo "prune-3dmodels: list file missing: $list" >&2; exit 2; }
    files=$(mktemp)
    sed -e 's/#.*//' -e 's/[[:space:]]*$//' -e '/^$/d' "$list" | while read -r d; do
      [ -d "$src/$d.3dshapes" ] || { echo "prune-3dmodels: no folder $d.3dshapes in the package (skipped)" >&2; continue; }
      (cd "$src" && find "$d.3dshapes" -type f \( -name '*.step' -o -name '*.stp' -o -name '*.stpz' \) \
        ! -size +"${max_kb}k" -print0) >> "$files"
    done
    tar -C "$src" --null -T "$files" -cf - | tar -C "$dest" -xf -
    rm -f "$files"
    ;;
  *) echo "prune-3dmodels: unknown mode '$mode' (none, all or common)" >&2; exit 2 ;;
esac
n=$(find "$dest" -type f | wc -l)
echo "3D models: mode=$mode, $n files, $(du -sh "$dest" | cut -f1)"
