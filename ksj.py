#!/usr/bin/env python
"""korean-small-judge 실행 진입점.

자주 쓰는 명령 (README 참고):
  python ksj.py check                      환경 점검
  python ksj.py setup                      llama.cpp 설치 (버전 고정)
  python ksj.py data                       KUDGE 데이터 준비
  python ksj.py pilot                      소규모 시험 실행 + 전체 소요 시간 추정
  python ksj.py run --target local         노트북에서 돌릴 구성 전부 실행 (이어 돌리기 지원)
  python ksj.py run --target cloud         Kaggle 에서 돌릴 구성 전부 실행
  python ksj.py status                     진행 상황
  python ksj.py analyze                    지표·표·그림 생성
"""
from __future__ import annotations

import argparse
import json
import platform
import shutil
import sys
import time

from ksjlib.config import (EXP, IS_WINDOWS, LOCK_FILE, MODELS, RESULTS_DIR, WORK_DIR, all_configs, die,
                        find_binary, get_model, gpu_info, log, read_lock)


def cmd_check(_a):
    ok = True
    print(f"Python      : {sys.version.split()[0]} ({platform.system()})")
    if sys.version_info < (3, 10):
        print("  ✗ Python 3.10 이상이 필요합니다.")
        ok = False
    print(f"GPU         : {gpu_info()}")
    lock = read_lock()
    print(f"llama.cpp   : {lock['tag'] if lock else '미설치 (python ksj.py setup)'}")
    for b in ("llama-server", "llama-quantize"):
        p = find_binary(b)
        print(f"  {b:15}: {p or '없음'}")
        ok &= p is not None
    try:
        from huggingface_hub import get_token
        tok = get_token()
    except Exception:  # noqa: BLE001
        tok = None
    print(f"HF 토큰     : {'설정됨' if tok else '없음 (Llama·Gemma 다운로드에 필요)'}")
    total, used, free = shutil.disk_usage(WORK_DIR if WORK_DIR.exists() else ".")
    print(f"작업 폴더   : {WORK_DIR}  (남은 공간 {free / 1e9:.0f} GB)")
    if free < 60e9:
        print("  ! 노트북 구성 전체에 약 60GB 이상이 필요합니다(--cleanup 옵션을 쓰면 줄어듭니다).")
    from ksjlib.selftest import run_selftest
    try:
        run_selftest(verbose=False)
        print("자체 검사   : 통과")
    except AssertionError as e:
        print(f"자체 검사   : 실패 {e}")
        ok = False
    print("\n" + ("준비 완료" if ok else "위의 ✗/없음 항목을 먼저 해결하세요."))


def cmd_setup(a):
    from ksjlib.setup_llamacpp import main
    main(force=a.force, cpu=a.cpu, cuda_arch=a.cuda_arch, manual_tag=a.tag)
    if IS_WINDOWS and LOCK_FILE.exists():
        log("다음: git add configs/llama_cpp.lock.json && git commit -m \"lock llama.cpp\" && git push")


def cmd_data(_a):
    from ksjlib.data import prepare
    prepare()


def cmd_build(a):
    from ksjlib.build import build_model
    targets = [get_model(n) for n in a.model] if a.model else MODELS
    for m in targets:
        quants = a.quant or [q for (mm, q) in all_configs(a.target, [m["name"]])]
        if a.target != "all":  # 양자화 원본으로 F16 파일은 항상 필요
            quants = sorted(set(quants) | {"F16"}, key=EXP["quants"].index)
        if quants:
            build_model(m, quants, cleanup_hf=a.cleanup)


def _configs_from_args(a):
    cfgs = all_configs(a.target, a.model, a.quant)
    if not cfgs:
        die("선택한 조건에 맞는 구성이 없습니다.")
    return cfgs


def cmd_run(a):
    from ksjlib.build import remove_gguf
    from ksjlib.data import prepare
    from ksjlib.runner import run_config
    from ksjlib.config import PREP_DATA_DIR
    if not (PREP_DATA_DIR / "manifest.json").exists():
        prepare()
    cfgs = _configs_from_args(a)
    import os
    if a.cleanup:
        os.environ["KSJ_CLEANUP_HF"] = "1"
    if a.hours:
        os.environ["KSJ_DEADLINE"] = str(time.time() + a.hours * 3600)
        log(f"시간 제한 {a.hours}시간: 넘으면 남은 문항은 건너뛰고 끝냅니다(다음 실행에서 이어서).")
    log(f"실행할 구성 {len(cfgs)}개: " + ", ".join(f"{m['name']}/{q}" for m, q in cfgs))
    summary = []
    for m, q in cfgs:
        dl = float(os.environ.get("KSJ_DEADLINE", "0") or 0)
        if dl and time.time() > dl:
            log("시간 제한에 도달해 남은 구성은 다음 실행으로 넘깁니다.")
            break
        summary.append(run_config(m, q, tasks=a.tasks, limit=a.limit, max_parallel=a.parallel))
        if a.cleanup:
            remove_gguf(m, q)
    bad = [s for s in summary if s["status"] != "ok"]
    if bad:
        log("시작하지 못한 구성: " + ", ".join(f"{s['model']}/{s['quant']}" for s in bad))
    log("완료. 진행 상황: python ksj.py status / 분석: python ksj.py analyze")


def cmd_pilot(a):
    """작은 모델 하나로 몇 문항만 돌려 파이프라인을 점검하고 전체 시간을 추정한다."""
    from ksjlib.data import load_task, prepare
    from ksjlib.runner import run_config
    prepare()
    m = get_model(a.model)
    root = RESULTS_DIR / "pilot"
    t0 = time.time()
    res = run_config(m, a.quant, tasks=EXP["tasks"], limit=a.limit, results_root=root, max_parallel=a.parallel)
    if res["status"] != "ok":
        die("파일럿 실패. 위 로그를 확인하세요.")
    spi = {t["task"]: t.get("s_per_item") for t in res["tasks"] if t.get("s_per_item")}
    print("\n===== 파일럿 결과 =====")
    from ksjlib.analyze import analyze
    df = analyze(root, summary_dir=root / "summary", mode="robust")
    if not df.empty:
        cols = [c for c in ("pt_acc", "pt_fail", "pa_acc", "pa_pc", "pa_fail") if c in df.columns]
        print(df[["display", "quant"] + cols].to_string(index=False))
    n = {t: len(load_task(t)) for t in EXP["tasks"]}
    base_b = m["params_b"]
    print("\n===== 전체 소요 시간 추정 (대략적인 값) =====")
    total_h = 0.0
    for mm, q in all_configs("local"):
        scale = (mm["params_b"] / base_b) * {"F16": 2.2, "Q8_0": 1.4, "Q4_K_M": 1.0, "Q3_K_M": 0.95}.get(q, 1.0) \
            / {"F16": 2.2, "Q8_0": 1.4, "Q4_K_M": 1.0, "Q3_K_M": 0.95}.get(a.quant, 1.0)
        h = sum(spi.get(t, 0) * n[t] for t in EXP["tasks"]) * scale / 3600
        total_h += h
        print(f"  {mm['name']:18} {q:7} ≈ {h:5.1f} 시간")
    print(f"  노트북 구성 합계 ≈ {total_h:.0f} 시간 (모델 크기 비례로 단순 추정, 실제와 다를 수 있음)")
    print(f"\n파일럿 소요: {(time.time() - t0) / 60:.1f}분, 결과 폴더: {root}")


def cmd_status(a):
    from ksjlib.data import load_task
    n = {t: len(load_task(t)) for t in EXP["tasks"]}
    print(f"{'모델':18} {'정밀도':7} {'위치':6} " + " ".join(f"{t:>14}" for t in EXP["tasks"]))
    for m, q in all_configs(a.target):
        d = RESULTS_DIR / "raw" / f"{m['name']}__{q}"
        cells = []
        for t in EXP["tasks"]:
            p = d / f"{t}.jsonl"
            done = 0
            if p.exists():
                ids = set()
                for line in open(p, encoding="utf-8"):
                    try:
                        r = json.loads(line)
                        if r.get("error_kind") in (None, "context"):
                            ids.add(r["id"])
                    except json.JSONDecodeError:
                        pass
                done = len(ids)
            cells.append(f"{done:>6}/{n[t]:<7}")
        where = "cloud" if q in (m.get("cloud_quants") or []) else "local"
        flag = " (시작 실패)" if (d / "FAILED_TO_START.json").exists() else ""
        print(f"{m['name']:18} {q:7} {where:6} " + " ".join(cells) + flag)


def cmd_analyze(a):
    from pathlib import Path
    from ksjlib.analyze import analyze, format_report
    root = Path(a.results) if a.results else None
    base = RESULTS_DIR / "summary"
    for mode in ("strict", "robust"):
        log(f"--- 판정 추출 방식: {mode} ---")
        analyze(root, summary_dir=base / mode, mode=mode)
    format_report(root, base)
    from ksjlib.mitigate import run as run_mitigation
    log("--- 오류 분해와 개선 기법(위치 보정·단계적 심판·다수결) ---")
    run_mitigation(root, base / "mitigation")
    print((base / "robust" / "tables.md").read_text(encoding="utf-8"))
    log(f"결과: {base / 'strict'} (공식 형식), {base / 'robust'} (판단 능력), "
        f"{base / 'mitigation'} (오류 분해·개선 기법), {base / 'format_compliance.csv'}")


def cmd_inspect(_a):
    from ksjlib.inspect_fail import inspect
    inspect()


def main():
    p = argparse.ArgumentParser(description="로컬 소형 LLM 심판 한국어 신뢰도 실험")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("check", help="환경 점검").set_defaults(fn=cmd_check)

    s = sub.add_parser("setup", help="llama.cpp 설치")
    s.add_argument("--force", action="store_true")
    s.add_argument("--cpu", action="store_true", help="(Linux) GPU 없이 CPU 빌드 — 테스트용")
    s.add_argument("--cuda-arch", default=None, help="(Linux) 예: 75 (T4)")
    s.add_argument("--tag", default=None, help="(Windows 수동 설치) 직접 받은 llama.cpp 릴리스 태그, 예: b6800")
    s.set_defaults(fn=cmd_setup)

    sub.add_parser("data", help="KUDGE 데이터 준비").set_defaults(fn=cmd_data)

    def common(sp, target_default="local"):
        sp.add_argument("--target", choices=["local", "cloud", "all"], default=target_default)
        sp.add_argument("--model", nargs="*", help="모델 이름 (models.yaml 의 name)")
        sp.add_argument("--quant", nargs="*", help="정밀도 (F16 Q8_0 Q4_K_M Q3_K_M)")
        sp.add_argument("--cleanup", action="store_true", help="디스크 절약: 다 쓴 파일 삭제")

    s = sub.add_parser("build", help="GGUF 변환·양자화만 미리 수행")
    common(s)
    s.set_defaults(fn=cmd_build)

    s = sub.add_parser("run", help="실험 실행")
    common(s)
    s.add_argument("--tasks", nargs="*", choices=["pointwise", "pairwise", "challenge"])
    s.add_argument("--limit", type=int, default=None, help="과제마다 앞에서 N개 문항만")
    s.add_argument("--parallel", type=int, default=None, help="동시 처리 수 상한")
    s.add_argument("--hours", type=float, default=None, help="이 시간이 지나면 깔끔하게 멈춤 (Kaggle 12시간 제한 대비)")
    s.set_defaults(fn=cmd_run)

    s = sub.add_parser("pilot", help="소규모 시험 실행")
    s.add_argument("--model", default="qwen3-1.7b")
    s.add_argument("--quant", default="Q4_K_M")
    s.add_argument("--limit", type=int, default=30)
    s.add_argument("--parallel", type=int, default=None)
    s.set_defaults(fn=cmd_pilot)

    s = sub.add_parser("status", help="진행 상황")
    s.add_argument("--target", choices=["local", "cloud", "all"], default="all")
    s.set_defaults(fn=cmd_status)

    sub.add_parser("inspect", help="판정 추출 실패 원인 진단").set_defaults(fn=cmd_inspect)

    s = sub.add_parser("analyze", help="결과 분석")
    s.add_argument("--results", default=None, help="결과 폴더 (기본: results/raw)")
    s.set_defaults(fn=cmd_analyze)

    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    main()
