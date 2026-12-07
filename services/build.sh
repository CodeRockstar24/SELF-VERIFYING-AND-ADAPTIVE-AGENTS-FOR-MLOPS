#!/usr/bin/env bash

set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"

IMAGE="${1:-verimlops-serving:v2}"

BUILD_DIR="$(mktemp -d)"

trap 'rm -rf "$BUILD_DIR"' EXIT

cp "$ROOT/services/Dockerfile" "$BUILD_DIR/"
cp "$ROOT/services/requirements.txt" "$BUILD_DIR/"
cp "$ROOT/services/telemetry.py" "$BUILD_DIR/"

cp -R "$ROOT/services/taxi-api" "$BUILD_DIR/"
cp -R "$ROOT/services/taxi-features" "$BUILD_DIR/"
cp -R "$ROOT/services/taxi-inference" "$BUILD_DIR/"

mkdir -p "$BUILD_DIR/models"

cp "$ROOT/ml_pipeline/models/xgboost.json" "$BUILD_DIR/models/"
cp "$ROOT/ml_pipeline/models/lightgbm.txt" "$BUILD_DIR/models/"
cp "$ROOT/ml_pipeline/models/baseline.json" "$BUILD_DIR/models/"

cp "$ROOT/ml_pipeline/manifests/dataset_partitions_2025.json" \
   "$BUILD_DIR/"

docker build \
  -t "$IMAGE" \
  "$BUILD_DIR"

k3d image import "$IMAGE" \
  -c verimlops

echo "Serving image built and imported successfully: $IMAGE"
