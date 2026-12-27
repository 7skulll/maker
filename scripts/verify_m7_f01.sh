#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
root=output/prj_ai_compute_funding_001/r004
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.
exec .venv/bin/maker1 cp verify-history --replay \
  --head 98bd928c1ed82c42d6320945093eebd0ad05fb46fc5b23fe98e16cae41773feb \
  --timeline-digest 47c0a0c95f4476684a3a4154c32b1ce03728a73288ce97fbfa53371dafb32de5 \
  --job "$root/final_v1/compute_funding_r004_f01" \
  --board "$root/verified/prj_ai_compute_funding_001/director/storyboard.json" \
  ../recon1/data/exports/handoffs/handoff_20261227_topic_bc2f88b52696_r001_7c44edc0 \
  ../recon1/data/exports/handoffs/handoff_20261227_topic_bc2f88b52696_r002_357a3c02 \
  ../draft/workspace/exports/handoff_20261227_prj_ai_compute_funding_001_r003 \
  ../draft/workspace/exports/handoff_20261227_prj_ai_compute_funding_001_r004 \
  "$root/m7/prj_ai_compute_funding_001_r005"
