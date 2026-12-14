#!/usr/bin/env bash
set -euo pipefail

PROJ="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${MASKER_PYTHON:-/opt/avatar-masker/.venv/bin/python}"

export MASKER_DATA_DIR="${MASKER_DATA_DIR:-/tmp/avatar-masker-coco-v6}"
export MASKER_MAX_EPOCH="${MASKER_MAX_EPOCH:-18}"
EXP_NAME="${EXP_NAME:-yolox_tiny_masker_v7}"
INIT_CKPT="${INIT_CKPT:-YOLOX_outputs/yolox_tiny_masker_v6/best_ckpt.pth}"

cd "$PROJ"
if [ -f "weights/yolox_tiny_masker.onnx" ] && [ ! -f "weights/yolox_tiny_masker_v6.onnx" ]; then
  cp "weights/yolox_tiny_masker.onnx" "weights/yolox_tiny_masker_v6.onnx"
fi
if [ -f "weights/yolox_tiny_masker_int8.onnx" ] && [ ! -f "weights/yolox_tiny_masker_v6_int8.onnx" ]; then
  cp "weights/yolox_tiny_masker_int8.onnx" "weights/yolox_tiny_masker_v6_int8.onnx"
fi
echo "=== Syncing COCO dataset to fast WSL ext4 ($MASKER_DATA_DIR) ==="
rm -rf "$MASKER_DATA_DIR"
cp -r "$PROJ/data/coco" "$MASKER_DATA_DIR"

rm -rf "YOLOX_outputs/${EXP_NAME}"
echo "=== Starting YOLOX-Tiny (${EXP_NAME}) @ 640x640 training (${MASKER_MAX_EPOCH} epochs, batch 64, FP16, init=${INIT_CKPT}) ==="
"$PY" -u scripts/run_yolox_train.py train \
  -f configs/yolox_tiny_masker.py \
  -d 1 -b 64 --fp16 \
  -c "$INIT_CKPT" \
  -expn "$EXP_NAME"

BEST_CKPT="YOLOX_outputs/${EXP_NAME}/best_ckpt.pth"
if [ ! -f "$BEST_CKPT" ]; then
  BEST_CKPT="YOLOX_outputs/${EXP_NAME}/latest_ckpt.pth"
fi

echo "=== Exporting ONNX (FP32) from ${BEST_CKPT} ==="
"$PY" -u scripts/run_yolox_train.py export_onnx \
  -f configs/yolox_tiny_masker.py \
  -c "$BEST_CKPT" \
  --output-name weights/yolox_tiny_masker.onnx \
  --decode-in-inference

echo "=== Generating FP16 + Dynamic INT8 ONNX models ==="
"$PY" - <<'EOF'
import os
import onnx
from onnxruntime.quantization import quantize_dynamic, QuantType

# INT8 dynamic quantization
quantize_dynamic(
    "weights/yolox_tiny_masker.onnx",
    "weights/yolox_tiny_masker_int8.onnx",
    weight_type=QuantType.QUInt8,
)
for p in ["weights/yolox_tiny_masker.onnx", "weights/yolox_tiny_masker_int8.onnx"]:
    print(f"  {p}: {os.path.getsize(p)/1024/1024:.2f} MB")
EOF
