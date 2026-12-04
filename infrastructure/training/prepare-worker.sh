#!/usr/bin/env bash
set -euo pipefail

NODE=k3d-verimlops-server-0
DEST=/var/lib/verimlops-training

docker exec "$NODE" mkdir -p \
  "$DEST/training" \
  "$DEST/manifests" \
  "$DEST/data/processed/partitions"

docker cp ml_pipeline/training/train_models.py \
  "$NODE:$DEST/training/train_models.py"

docker cp ml_pipeline/manifests/dataset_partitions_2025.json \
  "$NODE:$DEST/manifests/dataset_partitions_2025.json"

docker cp ml_pipeline/data/processed/partitions/training.parquet \
  "$NODE:$DEST/data/processed/partitions/training.parquet"

docker cp ml_pipeline/data/processed/partitions/calibration.parquet \
  "$NODE:$DEST/data/processed/partitions/calibration.parquet"

k3d image import verimlops-ml:local -c verimlops

echo "KUBERNETES TRAINING WORKER PREPARED"
