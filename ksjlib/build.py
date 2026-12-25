"""모델 준비: HF 원본 다운로드 → F16 GGUF 변환 → llama-quantize 로 양자화.

모든 정밀도를 같은 F16 GGUF 에서 같은 방법(imatrix 없음)으로 만들기 때문에
정밀도 외의 차이가 생기지 않는다.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

from .config import (EXP, HF_DIR, LLAMA_SRC, MODELS_DIR, die, find_binary, gguf_path, log,
                     sha256_file, write_json)

HF_PATTERNS = ["*.json", "*.safetensors", "*.model", "*.txt", "*.jinja", "tokenizer*", "*.tiktoken", "*.py"]


def _hf_download(model: dict):
    from huggingface_hub import snapshot_download
    from huggingface_hub.errors import GatedRepoError, RepositoryNotFoundError

    dest = HF_DIR / model["name"]
    if (dest / "config.json").exists() and list(dest.glob("*.safetensors")):
        return dest
    log(f"HF 원본 다운로드: {model['hf_id']} → {dest}")
    try:
        snapshot_download(repo_id=model["hf_id"], local_dir=str(dest), allow_patterns=HF_PATTERNS)
    except (GatedRepoError, RepositoryNotFoundError) as e:
        die(f"{model['hf_id']} 를 받을 수 없습니다. 라이선스 동의가 필요한 모델입니다.\n"
            f"  1) https://huggingface.co/{model['hf_id']} 에서 라이선스에 동의\n"
            f"  2) HF 토큰 설정 (README 참고)\n  원본 오류: {e}")
    return dest


def _convert_f16(model: dict, out):
    script = LLAMA_SRC / "convert_hf_to_gguf.py"
    if not script.exists():
        die("llama.cpp 소스가 없습니다. 먼저 `python ksj.py setup` 을 실행하세요.")
    src = _hf_download(model)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".gguf.part")
    log(f"F16 GGUF 변환: {model['name']}")
    env = dict(os.environ, PYTHONUTF8="1")
    subprocess.run([sys.executable, str(script), str(src), "--outtype", "f16", "--outfile", str(tmp)],
                   check=True, env=env)
    tmp.replace(out)


def _quantize(model: dict, quant: str, src, out):
    qbin = find_binary("llama-quantize")
    if not qbin:
        die("llama-quantize 실행 파일이 없습니다. `python ksj.py setup` 을 먼저 실행하세요.")
    tmp = out.with_suffix(".gguf.part")
    log(f"양자화: {model['name']} F16 → {quant}")
    subprocess.run([str(qbin), str(src), str(tmp), quant], check=True)
    tmp.replace(out)


def _record_sha(path):
    sha_file = path.with_suffix(".gguf.sha256")
    if not sha_file.exists():
        sha_file.write_text(sha256_file(path), encoding="utf-8")
    return sha_file.read_text(encoding="utf-8").strip()


def ensure_gguf(model: dict, quant: str):
    """필요한 GGUF 파일이 없으면 만들고, 경로를 돌려준다."""
    out = gguf_path(model, quant)
    if out.exists():
        return out
    f16 = gguf_path(model, "F16")
    if not f16.exists():
        _convert_f16(model, f16)
        _record_sha(f16)
        if os.environ.get("KSJ_CLEANUP_HF") == "1":  # 디스크 절약: 변환이 끝난 HF 원본 삭제
            shutil.rmtree(HF_DIR / model["name"], ignore_errors=True)
            log(f"HF 원본 삭제(디스크 절약): {model['name']}")
    if quant != "F16":
        _quantize(model, quant, f16, out)
    _record_sha(out)
    return out


def build_model(model: dict, quants: list[str] | None = None, cleanup_hf: bool = False) -> None:
    quants = quants or EXP["quants"]
    info = {}
    for q in quants:
        p = ensure_gguf(model, q)
        info[q] = {"file": p.name, "bytes": p.stat().st_size, "sha256": _record_sha(p)}
        log(f"  {p.name}: {p.stat().st_size / 1e9:.2f} GB")
    write_json(MODELS_DIR / model["name"] / "manifest.json", {"hf_id": model["hf_id"], "files": info})
    if cleanup_hf:
        shutil.rmtree(HF_DIR / model["name"], ignore_errors=True)
        log(f"HF 원본 삭제: {model['name']}")


def remove_gguf(model: dict, quant: str) -> None:
    p = gguf_path(model, quant)
    if p.exists() and quant != "F16":
        p.unlink()
        log(f"GGUF 삭제(디스크 절약): {p.name}")
