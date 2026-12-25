#!/usr/bin/env python
"""터미널에서 Kaggle 세션을 올리고 실행하는 스크립트 (브라우저 클릭 없이).

사용 예:
  python cloud/kaggle_push.py --session 1            # Qwen3-8B F16
  python cloud/kaggle_push.py --session 2            # Qwen3-8B Q8_0
  python cloud/kaggle_push.py --session 3            # Llama-3.2-3B + Qwen3-4B F16 (HF_TOKEN 필요)
  python cloud/kaggle_push.py --session 4            # Gemma-3-4B F16 (HF_TOKEN 필요)
  python cloud/kaggle_push.py --status               # 모든 세션 상태
  python cloud/kaggle_push.py --download             # 끝난 세션 결과 받기 → results/raw 에 풀기

필요한 것: pip install kaggle, Kaggle API 인증(README 참고), Kaggle 계정 전화번호 인증(GPU·인터넷 사용 조건).
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NB_TEMPLATE = ROOT / "cloud" / "kaggle_run.ipynb"
BUILD = ROOT / "cloud" / "_kaggle_build"
DOWNLOAD = ROOT / "cloud" / "_kaggle_output"

SESSIONS = {
    1: {"models": "qwen3-8b", "quants": "F16", "needs_hf": False},
    2: {"models": "qwen3-8b", "quants": "Q8_0", "needs_hf": False},
    3: {"models": "llama-3.2-3b qwen3-4b", "quants": "F16", "needs_hf": True},
    4: {"models": "gemma-3-4b", "quants": "F16", "needs_hf": True},
}


def kaggle(*args, check=True, capture=False):
    exe = shutil.which("kaggle")
    if not exe:
        sys.exit("kaggle 명령이 없습니다. 먼저 `pip install kaggle` 을 실행하세요.")
    return subprocess.run([exe, *args], check=check, text=True,
                          capture_output=capture)


USER_OVERRIDE = None


def username() -> str:
    if USER_OVERRIDE:
        return USER_OVERRIDE
    out = kaggle("config", "view", capture=True, check=False)
    for line in (out.stdout or "").splitlines():
        if "username" in line.lower():
            name = line.split(":", 1)[-1].strip()
            if name and name.lower() != "none":
                return name
    sys.exit("Kaggle 인증이 안 되어 있습니다. README의 'Kaggle 터미널 실행' 인증 단계를 먼저 하세요.")


def slug(n: int) -> str:
    return f"ksj-session-{n}"


def push(n: int, hours: float, dry: bool = False) -> None:
    s = SESSIONS[n]
    user = username()
    nb = json.loads(NB_TEMPLATE.read_text(encoding="utf-8"))
    nb["cells"][1]["source"] = [
        'REPO_URL = "https://github.com/qorwoals-dev/korean-small-judge"\n',
        f'ONLY_MODELS = "{s["models"]}"\n',
        f'ONLY_QUANTS = "{s["quants"]}"\n',
        f"HOURS = {hours}\n",
        'PREV_RESULTS = ""\n',
    ]
    out = BUILD / slug(n)
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    (out / f"{slug(n)}.ipynb").write_text(json.dumps(nb, ensure_ascii=False, indent=1), encoding="utf-8")
    meta = {
        "id": f"{user}/{slug(n)}",
        "title": slug(n),
        "code_file": f"{slug(n)}.ipynb",
        "language": "python",
        "kernel_type": "notebook",
        "is_private": True,
        "enable_gpu": True,
        "enable_internet": True,
        "machine_shape": "NvidiaTeslaT4",
        "dataset_sources": [], "competition_sources": [], "kernel_sources": [], "model_sources": [],
    }
    (out / "kernel-metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"세션 {n} 올리는 중: {s['models']} / {s['quants']} (최대 {hours}시간)")
    if dry:
        print(f"(dry) 만들어진 폴더: {out}")
        return
    kaggle("kernels", "push", "-p", str(out), "--accelerator", "NvidiaTeslaT4")
    print(f"\n실행 시작됨 → https://www.kaggle.com/code/{user}/{slug(n)}")
    if s["needs_hf"]:
        print("\n⚠ 이 세션은 Llama/Gemma 다운로드에 HF_TOKEN 이 필요합니다.\n"
              "  위 주소의 노트북을 브라우저에서 열고 Add-ons → Secrets 에서 HF_TOKEN 을 이 노트북에 연결한 뒤,\n"
              "  같은 명령을 한 번 더 실행하세요(시크릿 연결은 처음 한 번만).")


def status() -> None:
    user = username()
    for n in SESSIONS:
        r = kaggle("kernels", "status", f"{user}/{slug(n)}", check=False, capture=True)
        msg = (r.stdout or r.stderr or "").strip().splitlines()
        print(f"세션 {n}: {msg[-1] if msg else '(없음)'}")


def download() -> None:
    user = username()
    dest_raw = ROOT / "results" / "raw"
    dest_raw.mkdir(parents=True, exist_ok=True)
    for n in SESSIONS:
        d = DOWNLOAD / slug(n)
        d.mkdir(parents=True, exist_ok=True)
        r = kaggle("kernels", "output", f"{user}/{slug(n)}", "-p", str(d), "-o",
                   "--file-pattern", r"cloud_results\.zip", check=False, capture=True)
        z = d / "cloud_results.zip"
        if z.exists():
            with zipfile.ZipFile(z) as f:
                f.extractall(dest_raw)
            print(f"세션 {n}: 결과를 {dest_raw} 에 풀었습니다.")
        else:
            print(f"세션 {n}: 아직 결과 없음 ({(r.stderr or r.stdout or '').strip()[:120]})")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", type=int, choices=sorted(SESSIONS))
    ap.add_argument("--hours", type=float, default=10.5)
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--download", action="store_true")
    ap.add_argument("--user", default=None, help="Kaggle 사용자 이름 (자동 인식이 안 될 때)")
    ap.add_argument("--dry", action="store_true", help="올리지 않고 폴더만 만들어 보기")
    a = ap.parse_args()
    global USER_OVERRIDE
    USER_OVERRIDE = a.user
    if a.status:
        status()
    elif a.download:
        download()
    elif a.session:
        push(a.session, a.hours, a.dry)
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
