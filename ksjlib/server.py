"""llama-server 실행·종료 관리."""
from __future__ import annotations

import socket
import subprocess
import time

import requests

from .config import EXP, RESULTS_DIR, die, find_binary, log


class ServerStartError(RuntimeError):
    pass


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class LlamaServer:
    def __init__(self, gguf, n_parallel: int, log_path):
        self.gguf = gguf
        self.n_parallel = n_parallel
        self.log_path = log_path
        self.port = _free_port()
        self.proc = None
        self.args: list[str] = []

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> "LlamaServer":
        binary = find_binary("llama-server")
        if not binary:
            die("llama-server 를 찾지 못했습니다. `python ksj.py setup` 을 먼저 실행하세요.")
        s = EXP["server"]
        ctx = int(s["ctx_per_slot"]) * self.n_parallel
        self.args = [
            str(binary), "-m", str(self.gguf),
            "--host", "127.0.0.1", "--port", str(self.port),
            "-ngl", "999",                       # 모든 레이어를 GPU에 올림
            "-c", str(ctx), "-np", str(self.n_parallel),
            "-fa", str(s.get("flash_attn", "on")),
            "--jinja", "--reasoning-format", "none",
            "--seed", str(EXP["generation"]["seed"]),
            "--no-webui",
        ]
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._logf = open(self.log_path, "w", encoding="utf-8", errors="replace")
        log(f"llama-server 시작 (동시 처리 {self.n_parallel}, 컨텍스트 {ctx}) …")
        self.proc = subprocess.Popen(self.args, stdout=self._logf, stderr=subprocess.STDOUT)
        deadline = time.time() + float(s.get("startup_timeout_s", 900))
        while time.time() < deadline:
            if self.proc.poll() is not None:
                self._logf.close()
                raise ServerStartError(self._tail())
            try:
                r = requests.get(f"{self.url}/health", timeout=5)
                if r.status_code == 200:
                    log("llama-server 준비 완료")
                    return self
            except requests.RequestException:
                pass
            time.sleep(2)
        self.stop()
        raise ServerStartError("시작 시간 초과\n" + self._tail())

    def _tail(self, n: int = 30) -> str:
        try:
            lines = self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()
            return "\n".join(lines[-n:])
        except OSError:
            return ""

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def props(self) -> dict:
        try:
            return requests.get(f"{self.url}/props", timeout=10).json()
        except Exception:  # noqa: BLE001
            return {}

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        if getattr(self, "_logf", None) and not self._logf.closed:
            self._logf.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.stop()


def start_with_fallback(gguf, log_dir, max_parallel: int | None = None) -> LlamaServer:
    """VRAM이 부족해 시작이 실패하면 동시 처리 수를 줄여 다시 시도한다."""
    top = int(max_parallel or EXP["server"]["max_parallel"])
    tries = [n for n in (top, 2, 1) if n <= top]
    tries = list(dict.fromkeys(tries))
    last = ""
    for n in tries:
        srv = LlamaServer(gguf, n, log_dir / f"server_np{n}.log")
        try:
            return srv.start()
        except ServerStartError as e:
            last = str(e)
            log(f"동시 처리 {n}개로는 시작하지 못했습니다(대개 VRAM 부족). 줄여서 다시 시도합니다.")
    raise ServerStartError(
        "llama-server 를 시작하지 못했습니다. 이 구성은 이 GPU에 너무 클 수 있습니다 "
        "(models.yaml 의 cloud_quants 로 옮기는 것을 고려하세요).\n--- 마지막 로그 ---\n" + last
    )


RESULTS_DIR.mkdir(parents=True, exist_ok=True)
