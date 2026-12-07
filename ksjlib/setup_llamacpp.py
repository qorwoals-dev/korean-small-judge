"""llama.cpp 설치.

- Windows: GitHub 릴리스에서 CUDA용 실행 파일(zip)을 받고, 같은 태그의 소스(변환 스크립트용)를 받는다.
- Linux(Kaggle/Colab): lock 파일의 태그를 소스로 받아 CUDA로 빌드한다.
두 환경이 같은 태그를 쓰도록 configs/llama_cpp.lock.json 에 버전을 고정한다.
"""
from __future__ import annotations

import io
import re
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime, timezone

import requests

from .config import (EXP, IS_WINDOWS, LLAMA_BIN, LLAMA_DIR, LLAMA_SRC, LOCK_FILE, die,
                     find_binary, log, read_lock, write_json)

API = "https://api.github.com/repos/ggml-org/llama.cpp"
HEADERS = {"Accept": "application/vnd.github+json", "User-Agent": "korean-small-judge"}


def _get(url: str, **kw):
    r = requests.get(url, headers=HEADERS, timeout=120, **kw)
    if r.status_code == 403 and "rate limit" in r.text.lower():
        die("GitHub API 호출 한도를 넘었습니다. 1시간 뒤 다시 실행하거나, 환경변수 GITHUB_TOKEN 을 설정하세요.")
    r.raise_for_status()
    return r


def _pick_windows_assets(release: dict, cuda_major: str):
    """릴리스에서 Windows CUDA x64 실행 파일 zip 과 cudart zip 을 고른다."""
    names = [a["name"] for a in release.get("assets", [])]
    pat = re.compile(r"bin-win-cuda-?(\d+)(?:\.(\d+))?.*x64\.zip$", re.I)
    mains = []
    for a in release.get("assets", []):
        n = a["name"]
        if n.lower().startswith("cudart"):
            continue
        m = pat.search(n)
        if m:
            mains.append((m.group(1), m.group(2) or "0", a))
    if not mains:
        return None, None, names
    # 선호 CUDA 메이저 버전 우선, 그 안에서 가장 높은 마이너 버전
    mains.sort(key=lambda t: (t[0] == cuda_major, int(t[0]), int(t[1])), reverse=True)
    major, minor, main = mains[0]
    cudart = None
    for a in release.get("assets", []):
        n = a["name"].lower()
        if n.startswith("cudart") and f"cuda-{major}.{minor}" in n and "x64" in n:
            cudart = a
    if cudart is None:
        for a in release.get("assets", []):
            n = a["name"].lower()
            if n.startswith("cudart") and f"cuda-{major}" in n and "x64" in n:
                cudart = a
    return main, cudart, names


def _download_extract(url: str, dest, desc: str) -> None:
    log(f"다운로드: {desc}")
    r = requests.get(url, headers={"User-Agent": "korean-small-judge"}, timeout=600, stream=True)
    r.raise_for_status()
    buf = io.BytesIO()
    total = 0
    for chunk in r.iter_content(1 << 20):
        buf.write(chunk)
        total += len(chunk)
    log(f"  {total / 1e6:.1f} MB 받음, 압축 해제 중…")
    with zipfile.ZipFile(buf) as z:
        z.extractall(dest)


def _download_source(tag: str) -> None:
    if (LLAMA_SRC / "convert_hf_to_gguf.py").exists():
        log("llama.cpp 소스가 이미 있습니다.")
        return
    tmp = LLAMA_DIR / "_src_tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    _download_extract(f"https://github.com/ggml-org/llama.cpp/archive/refs/tags/{tag}.zip", tmp,
                      f"llama.cpp 소스 ({tag})")
    inner = next(tmp.iterdir())
    if LLAMA_SRC.exists():
        shutil.rmtree(LLAMA_SRC)
    shutil.move(str(inner), str(LLAMA_SRC))
    shutil.rmtree(tmp, ignore_errors=True)


def _install_convert_requirements() -> None:
    req = LLAMA_SRC / "requirements" / "requirements-convert_hf_to_gguf.txt"
    if not req.exists():
        die(f"{req} 가 없습니다. llama.cpp 소스 다운로드를 확인하세요.")
    log("GGUF 변환에 필요한 파이썬 패키지 설치 (torch CPU 포함, 몇 분 걸립니다)…")
    subprocess.run([sys.executable, "-m", "pip", "install", "-r", str(req)], check=True,
                   cwd=str(req.parent))


def _colocate_dlls() -> None:
    """cudart DLL 들을 llama-server.exe 와 같은 폴더로 모은다 (zip 구조가 달라도 동작하도록)."""
    srv = find_binary("llama-server")
    if not srv:
        return
    for dll in LLAMA_BIN.rglob("*.dll"):
        if dll.parent != srv.parent and not (srv.parent / dll.name).exists():
            shutil.copy2(dll, srv.parent / dll.name)


def setup_windows(force: bool = False, manual_tag: str | None = None) -> None:
    lock = read_lock()
    cuda_major = str(EXP["llama_cpp"].get("cuda_major", "12"))
    want = EXP["llama_cpp"].get("tag", "auto")

    if find_binary("llama-server") and not lock and manual_tag:
        # 수동 설치: 사용자가 tools/llama.cpp/bin 에 직접 압축을 푼 경우
        write_json(LOCK_FILE, {"tag": manual_tag, "windows_asset": "manual",
                               "locked_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
        lock = read_lock()
        log(f"수동 설치한 llama.cpp 를 {manual_tag} 로 고정했습니다.")

    if find_binary("llama-server") and lock and not force:
        log(f"llama.cpp {lock['tag']} 가 이미 설치되어 있습니다. (다시 설치: --force)")
    else:
        if lock:
            release = _get(f"{API}/releases/tags/{lock['tag']}").json()
            main, cudart, names = _pick_windows_assets(release, cuda_major)
            if main is None:
                die(f"고정된 태그 {lock['tag']} 에 Windows CUDA 빌드가 없습니다. 자산 목록: {names}")
        elif want != "auto":
            release = _get(f"{API}/releases/tags/{want}").json()
            main, cudart, names = _pick_windows_assets(release, cuda_major)
            if main is None:
                die(f"태그 {want} 에 Windows CUDA 빌드가 없습니다. 자산 목록: {names}")
        else:
            log("Windows CUDA 빌드가 있는 최신 llama.cpp 릴리스를 찾는 중…")
            release = main = cudart = None
            for page in (1, 2, 3, 4, 5):
                for rel in _get(f"{API}/releases", params={"per_page": 30, "page": page}).json():
                    # llama.cpp 는 바이너리가 있는 릴리스를 "Pre-release" 로 표시하므로 draft 만 건너뜀
                    if rel.get("draft"):
                        continue
                    mm, cc, _ = _pick_windows_assets(rel, cuda_major)
                    if mm is not None and cc is not None:
                        release, main, cudart = rel, mm, cc
                        break
                if release:
                    break
            if release is None:
                die("Windows CUDA 빌드가 포함된 릴리스를 찾지 못했습니다. README의 '수동 설치'를 참고하세요.")

        tag = release["tag_name"]
        if LLAMA_BIN.exists():
            shutil.rmtree(LLAMA_BIN)
        LLAMA_BIN.mkdir(parents=True, exist_ok=True)
        _download_extract(main["browser_download_url"], LLAMA_BIN, main["name"])
        if cudart is not None:
            _download_extract(cudart["browser_download_url"], LLAMA_BIN, cudart["name"])
        else:
            log("주의: cudart zip 을 찾지 못했습니다. CUDA 런타임이 PC에 설치되어 있어야 합니다.")
        _colocate_dlls()
        lock = {
            "tag": tag,
            "windows_asset": main["name"],
            "windows_cudart": cudart["name"] if cudart else None,
            "locked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        write_json(LOCK_FILE, lock)
        log(f"llama.cpp {tag} 설치 완료. 버전이 {LOCK_FILE.name} 에 고정되었습니다 → 이 파일을 git에 커밋하세요.")

    _download_source(read_lock()["tag"])
    _install_convert_requirements()


def setup_linux(force: bool = False, cpu: bool = False, cuda_arch: str | None = None) -> None:
    lock = read_lock()
    tag = (lock or {}).get("tag") or (None if EXP["llama_cpp"].get("tag") == "auto" else EXP["llama_cpp"]["tag"])
    if not tag:
        die("configs/llama_cpp.lock.json 이 없습니다. 먼저 Windows 노트북에서 setup 을 실행하고 lock 파일을 커밋·푸시하세요.\n"
            "(또는 configs/experiment.yaml 의 llama_cpp.tag 에 태그를 직접 적으세요.)")
    if find_binary("llama-server") and find_binary("llama-quantize") and not force:
        log(f"llama.cpp {tag} 빌드가 이미 있습니다.")
    else:
        if not (LLAMA_SRC / "CMakeLists.txt").exists():
            LLAMA_DIR.mkdir(parents=True, exist_ok=True)
            subprocess.run(["git", "clone", "--depth", "1", "--branch", tag,
                            "https://github.com/ggml-org/llama.cpp", str(LLAMA_SRC)], check=True)
        args = ["cmake", "-B", "build", "-DLLAMA_CURL=OFF", "-DLLAMA_BUILD_TESTS=OFF",
                "-DLLAMA_BUILD_EXAMPLES=OFF", "-DCMAKE_BUILD_TYPE=Release"]
        if not cpu:
            args.append("-DGGML_CUDA=ON")
            if cuda_arch:
                args.append(f"-DCMAKE_CUDA_ARCHITECTURES={cuda_arch}")
        log("llama.cpp 빌드 중 (10~20분 걸릴 수 있습니다)…")
        subprocess.run(args, check=True, cwd=LLAMA_SRC)
        subprocess.run(["cmake", "--build", "build", "--config", "Release", "-j",
                        "--target", "llama-server", "llama-quantize"], check=True, cwd=LLAMA_SRC)
        if lock is None:
            write_json(LOCK_FILE, {"tag": tag, "locked_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    _install_convert_requirements()


def main(force: bool = False, cpu: bool = False, cuda_arch: str | None = None,
         manual_tag: str | None = None) -> None:
    if IS_WINDOWS:
        setup_windows(force, manual_tag)
    else:
        setup_linux(force, cpu=cpu, cuda_arch=cuda_arch)
    srv = find_binary("llama-server")
    qz = find_binary("llama-quantize")
    if not srv or not qz:
        die("llama-server / llama-quantize 를 찾지 못했습니다.")
    log(f"llama-server: {srv}")
    log(f"llama-quantize: {qz}")
