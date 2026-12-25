"""심판 실행기: 한 (모델, 정밀도) 구성에 대해 모든 문항을 채점하고 결과를 jsonl 로 저장한다.

- 중간에 꺼져도 다시 실행하면 이미 끝난 문항은 건너뛴다(이어 돌리기).
- 결과: results/raw/<모델>__<정밀도>/<과제>.jsonl
"""
from __future__ import annotations

import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import requests
from tqdm import tqdm

from .build import ensure_gguf
from .config import EXP, RESULTS_DIR, gpu_info, log, read_lock, sha256_file, write_json
from .data import load_task
from .parse import parse
from .server import ServerStartError, start_with_fallback


class ServerDied(RuntimeError):
    pass


def config_dir(model: dict, quant: str, results_root: Path | None = None) -> Path:
    return (results_root or RESULTS_DIR / "raw") / f"{model['name']}__{quant}"


def _done_ids(path: Path) -> set[str]:
    done = set()
    if path.exists():
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue  # 강제 종료로 잘린 마지막 줄
                if rec.get("error_kind") in (None, "context"):  # 연결 오류는 다시 시도
                    done.add(rec["id"])
    return done


def _request(srv, model: dict, prompt: str) -> dict:
    g = EXP["generation"]
    body = {
        "messages": [{"role": "user", "content": prompt}],
        "temperature": g["temperature"],
        "max_tokens": g["max_tokens"],
        "seed": g["seed"],
        "cache_prompt": False,          # 재현성: 배치 구성에 따른 수치 차이 방지
    }
    if model.get("disable_thinking"):
        body["chat_template_kwargs"] = {"enable_thinking": False}
    t0 = time.time()
    r = requests.post(f"{srv.url}/v1/chat/completions", json=body,
                      timeout=float(EXP["server"]["request_timeout_s"]))
    dt = time.time() - t0
    if r.status_code == 200:
        j = r.json()
        ch = j["choices"][0]
        usage = j.get("usage", {})
        return {"raw": ch["message"].get("content") or "", "finish_reason": ch.get("finish_reason"),
                "prompt_tokens": usage.get("prompt_tokens"), "completion_tokens": usage.get("completion_tokens"),
                "latency_s": round(dt, 3), "error_kind": None}
    text = r.text[:500]
    kind = "context" if ("context" in text.lower() and ("exceed" in text.lower() or "too long" in text.lower())) else "http"
    return {"raw": None, "finish_reason": None, "prompt_tokens": None, "completion_tokens": None,
            "latency_s": round(dt, 3), "error_kind": kind, "error": f"{r.status_code}: {text}"}


def run_task(srv, model: dict, task: str, out_dir: Path, limit: int | None = None) -> dict:
    items = load_task(task)
    if limit:
        if task == "pointwise":
            items = items[:limit]
        else:  # 같은 문항의 두 순서를 함께 유지
            keep = list(dict.fromkeys(r["item"] for r in items))[:limit]
            ks = set(keep)
            items = [r for r in items if r["item"] in ks]
    out_path = out_dir / f"{task}.jsonl"
    done = _done_ids(out_path)
    todo = [r for r in items if r["id"] not in done]
    log(f"[{task}] 전체 {len(items)} / 완료 {len(items) - len(todo)} / 남음 {len(todo)}")
    if not todo:
        return {"task": task, "n": len(items), "new": 0}

    lock = threading.Lock()
    stats = {"prompt_tokens": 0, "completion_tokens": 0}
    t_start = time.time()
    with open(out_path, "a", encoding="utf-8") as fout, \
            ThreadPoolExecutor(max_workers=srv.n_parallel) as pool:

        deadline = float(os.environ.get("KSJ_DEADLINE", "0") or 0)

        def work(rec):
            if deadline and time.time() > deadline:   # 시간 제한: 요청하지 않고 건너뜀(다음에 이어서)
                return {"skipped": True}
            for attempt in range(3):
                if not srv.alive():
                    raise ServerDied("llama-server 가 종료되었습니다.")
                try:
                    res = _request(srv, model, rec["prompt"])
                    if res["error_kind"] == "http" and attempt < 2:
                        time.sleep(3)
                        continue
                    break
                except requests.RequestException as e:
                    res = {"raw": None, "error_kind": "connection", "error": str(e)[:300]}
                    time.sleep(5)
            out = {k: v for k, v in rec.items() if k != "prompt"}
            out.update(res)
            out["pred"] = parse(task, res.get("raw"))
            with lock:
                fout.write(json.dumps(out, ensure_ascii=False) + "\n")
                fout.flush()
                stats["prompt_tokens"] += res.get("prompt_tokens") or 0
                stats["completion_tokens"] += res.get("completion_tokens") or 0
            return out

        futures = [pool.submit(work, r) for r in todo]
        fails = 0
        for fut in tqdm(as_completed(futures), total=len(futures), desc=f"{model['name']}:{task}", unit="건"):
            rec = fut.result()
            if rec.get("skipped"):
                continue
            if rec.get("pred") is None:
                fails += 1
    elapsed = time.time() - t_start
    log(f"[{task}] {len(todo)}건 {elapsed / 60:.1f}분, 판정 추출 실패 {fails}건")
    return {"task": task, "n": len(items), "new": len(todo), "elapsed_s": round(elapsed, 1),
            "s_per_item": round(elapsed / max(1, len(todo)), 3), **stats}


def run_config(model: dict, quant: str, tasks: list[str] | None = None, limit: int | None = None,
               results_root: Path | None = None, max_parallel: int | None = None) -> dict:
    tasks = tasks or EXP["tasks"]
    out_dir = config_dir(model, quant, results_root)
    out_dir.mkdir(parents=True, exist_ok=True)
    gguf = ensure_gguf(model, quant)
    sha_file = gguf.with_suffix(".gguf.sha256")
    sha = sha_file.read_text().strip() if sha_file.exists() else sha256_file(gguf)

    log(f"===== {model['display']} / {quant} =====")
    try:
        srv = start_with_fallback(gguf, out_dir / "logs", max_parallel)
    except ServerStartError as e:
        log(str(e))
        write_json(out_dir / "FAILED_TO_START.json", {"error": str(e)[-3000:],
                                                     "at": datetime.now(timezone.utc).isoformat()})
        return {"model": model["name"], "quant": quant, "status": "server_failed"}

    task_stats = []
    with srv:
        props = srv.props()
        for task in tasks:
            task_stats.append(run_task(srv, model, task, out_dir, limit))

    meta_path = out_dir / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {"runs": []}
    meta.update({
        "model": model["name"], "display": model["display"], "hf_id": model["hf_id"], "quant": quant,
        "gguf_file": gguf.name, "gguf_sha256": sha, "llama_cpp": read_lock(), "gpu": gpu_info(),
        "server_args": [a if i == 0 else a for i, a in enumerate(srv.args[1:])],
        "n_parallel": srv.n_parallel, "generation": EXP["generation"],
        "chat_template_head": (props.get("chat_template") or "")[:300],
    })
    meta["runs"].append({"finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                         "limit": limit, "tasks": task_stats})
    write_json(meta_path, meta)
    if (out_dir / "FAILED_TO_START.json").exists():
        (out_dir / "FAILED_TO_START.json").unlink()
    return {"model": model["name"], "quant": quant, "status": "ok", "tasks": task_stats}
