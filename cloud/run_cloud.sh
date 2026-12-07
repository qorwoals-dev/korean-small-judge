#!/usr/bin/env bash
# Linux GPU 서버(Colab, Kaggle, 임대 서버)에서 cloud 구성을 돌리는 스크립트
#   사용: HF_TOKEN=hf_xxx bash cloud/run_cloud.sh [CUDA_ARCH]   (T4=75, L4=89, A100=80)
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONUTF8=1
export KSJ_WORK_DIR="${KSJ_WORK_DIR:-/tmp/ksj}"
ARCH="${1:-75}"
pip install -q -r requirements.txt
python ksj.py setup --cuda-arch "$ARCH"
python ksj.py data
python ksj.py run --target cloud --cleanup
python ksj.py status --target cloud
python - <<'PY'
import shutil; shutil.make_archive("results/cloud_results", "zip", "results/raw"); print("results/cloud_results.zip")
PY
