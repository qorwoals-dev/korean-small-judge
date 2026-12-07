"""설정·경로·공통 유틸리티."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CONFIGS = ROOT / "configs"
LOCK_FILE = CONFIGS / "llama_cpp.lock.json"
DATA_DIR = ROOT / "data"
RAW_DATA_DIR = DATA_DIR / "raw"
PREP_DATA_DIR = DATA_DIR / "prepared"
RESULTS_DIR = ROOT / "results"
IS_WINDOWS = platform.system() == "Windows"

# KUDGE 데이터 고정 버전 (재현성을 위해 커밋/리비전을 고정)
KUDGE_HF_REVISION = "7168dc844bb043fe0b0b0ee860da4dd20a67e5a2"
KUDGE_GH_COMMIT = "09e13166f9f6a227cabaf82b177342a53c507d40"


def load_yaml(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


EXP = load_yaml(Path(os.environ.get("KSJ_EXPERIMENT_FILE") or CONFIGS / "experiment.yaml"))
MODELS = load_yaml(Path(os.environ.get("KSJ_MODELS_FILE") or CONFIGS / "models.yaml"))["models"]

WORK_DIR = Path(os.environ.get("KSJ_WORK_DIR") or (ROOT / EXP.get("work_dir", "."))).resolve()
TOOLS_DIR = WORK_DIR / "tools"
LLAMA_DIR = TOOLS_DIR / "llama.cpp"
LLAMA_SRC = LLAMA_DIR / "src"
LLAMA_BIN = LLAMA_DIR / "bin"
MODELS_DIR = WORK_DIR / "models"
HF_DIR = WORK_DIR / "hf_models"


def log(msg: str) -> None:
    print(f"[ksj] {msg}", flush=True)


def die(msg: str) -> None:
    print(f"\n[ksj][오류] {msg}\n", file=sys.stderr, flush=True)
    sys.exit(1)


def exe(name: str) -> str:
    return name + (".exe" if IS_WINDOWS else "")


def find_binary(name: str) -> Path | None:
    """llama.cpp 실행 파일 위치를 찾는다 (bin 폴더 → 소스 빌드 폴더 순)."""
    for base in (LLAMA_BIN, LLAMA_SRC / "build" / "bin"):
        if base.exists():
            hits = sorted(base.rglob(exe(name)))
            if hits:
                return hits[0]
    return None


def read_lock() -> dict | None:
    if LOCK_FILE.exists():
        return json.loads(LOCK_FILE.read_text(encoding="utf-8"))
    return None


def write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")


def sha256_file(path: Path, chunk: int = 1 << 22) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def get_model(name: str) -> dict:
    for m in MODELS:
        if m["name"] == name:
            return m
    die(f"configs/models.yaml 에 '{name}' 모델이 없습니다. 가능한 값: {[m['name'] for m in MODELS]}")


def config_target(model: dict, quant: str) -> str:
    return "cloud" if quant in (model.get("cloud_quants") or []) else "local"


def all_configs(target: str = "all", models: list[str] | None = None, quants: list[str] | None = None):
    """(model, quant) 조합 목록. target: local / cloud / all"""
    out = []
    for m in MODELS:
        if models and m["name"] not in models:
            continue
        for q in EXP["quants"]:
            if quants and q not in quants:
                continue
            if target != "all" and config_target(m, q) != target:
                continue
            out.append((m, q))
    return out


def gguf_path(model: dict, quant: str) -> Path:
    return MODELS_DIR / model["name"] / f"{model['name']}-{quant}.gguf"


def gpu_info() -> str:
    if shutil.which("nvidia-smi") is None:
        return "nvidia-smi 없음"
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=30,
        )
        return out.stdout.strip().replace("\n", " | ")
    except Exception as e:  # noqa: BLE001
        return f"확인 실패: {e}"
