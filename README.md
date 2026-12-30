# korean-small-judge

**로컬 소형 LLM 심판은 한국어 응답을 믿을 만하게 평가하는가?**
모델 크기와 양자화 수준에 따른 LLM-as-a-Judge 신뢰도 실험 코드입니다.
(2027 동계 청소년 IT학술대회 투고 논문용)

- 데이터: [KUDGE](https://huggingface.co/datasets/HAERAE-HUB/KUDGE) (한국어 인간 판정 메타 평가 데이터, Son et al., 2024)
- 심판 모델 6종 × 정밀도 4단계(F16, Q8_0, Q4_K_M, Q3_K_M) = **24개 구성**
- 실행 엔진: [llama.cpp](https://github.com/ggml-org/llama.cpp) `llama-server` (CUDA)
- 측정: 인간 판정 일치도(RQ1), 위치 편향(RQ2), 한국어·영어 격차(RQ3)

| 모델 | F16 | Q8_0 | Q4_K_M | Q3_K_M |
|---|---|---|---|---|
| Qwen3-1.7B | 노트북 | 노트북 | 노트북 | 노트북 |
| EXAONE-3.5-2.4B | 노트북 | 노트북 | 노트북 | 노트북 |
| Llama-3.2-3B | **Kaggle** | 노트북 | 노트북 | 노트북 |
| Qwen3-4B | **Kaggle** | 노트북 | 노트북 | 노트북 |
| Gemma-3-4B | **Kaggle** | 노트북 | 노트북 | 노트북 |
| Qwen3-8B | **Kaggle** | **Kaggle** | 노트북 | 노트북 |

노트북(RTX 4060 Laptop 8GB)에 들어가지 않는 6개 구성은 Kaggle(T4 × 2)에서 돌립니다.
어느 쪽에서 돌릴지는 `configs/models.yaml` 의 `cloud_quants` 로 바꿀 수 있습니다.

---

## 0. 준비물 (Windows 노트북)

| 항목 | 내용 |
|---|---|
| NVIDIA 드라이버 | 최신 버전으로 업데이트 (GeForce Experience 또는 nvidia.com) |
| Python | **3.12** 권장 — [python.org](https://www.python.org/downloads/) 설치 화면에서 **"Add python.exe to PATH" 체크** |
| Git | [git-scm.com](https://git-scm.com/download/win) |
| 디스크 | 여유 공간 **100GB 이상** 권장 (부족하면 아래 `--cleanup` 참고) |
| Hugging Face 계정 | 토큰 발급 + Llama·Gemma 라이선스 동의 (아래 1-2) |

## 1. 처음 한 번만 하는 설정

### 1-1. 코드 받기
```bat
cd C:\
git clone https://github.com/qorwoals-dev/korean-small-judge.git
cd korean-small-judge
```
> 경로에 한글이나 공백이 없는 곳(예: `C:\korean-small-judge`)을 권장합니다.

### 1-2. Hugging Face 토큰과 라이선스
1. https://huggingface.co/settings/tokens 에서 **Read** 권한 토큰을 만듭니다.
2. 아래 두 페이지에 로그인한 상태로 들어가 라이선스에 **동의**합니다 (승인까지 몇 분~몇 시간).
   - https://huggingface.co/meta-llama/Llama-3.2-3B-Instruct
   - https://huggingface.co/google/gemma-3-4b-it
3. 토큰은 1-3 설정이 끝난 뒤 다음 명령으로 등록합니다.
   ```bat
   .venv\Scripts\activate
   python -c "from huggingface_hub import login; login()"
   ```

### 1-3. 자동 설정
`setup_windows.bat` 을 **더블클릭**합니다. 다음을 자동으로 합니다.
1. 가상환경(.venv) 만들기, 패키지 설치
2. llama.cpp CUDA 실행 파일 설치 → 버전을 `configs/llama_cpp.lock.json` 에 고정
3. GGUF 변환 도구(torch CPU 등) 설치
4. KUDGE 데이터 다운로드·준비
5. 환경 점검(`python ksj.py check`)

### 1-4. 버전 고정 파일 커밋 (중요!)
Kaggle 에서도 **같은 llama.cpp 버전**을 쓰기 위해 lock 파일을 올립니다.
```bat
git add configs/llama_cpp.lock.json
git commit -m "lock llama.cpp version"
git push
```

## 2. 파일럿 (꼭 먼저!)
`run_pilot.bat` 을 더블클릭합니다. Qwen3-1.7B(Q4_K_M)를 받아 변환한 뒤 과제마다 30문항만 돌려
**파이프라인이 제대로 되는지 확인하고 전체 소요 시간을 추정**합니다.
- 결과는 `results\pilot` 에 저장되며 본 실험 결과와 섞이지 않습니다.
- `pt_fail`, `pa_fail`(판정 추출 실패율)이 비정상적으로 높으면 본 실험 전에 팀과 상의하세요.

## 3. 본 실험 (노트북)
`run_local.bat` 을 더블클릭합니다. 노트북에서 돌릴 구성을 차례로 실행합니다
(처음 18개 + 피드백 반영으로 추가한 국산 모델 2종 × 4정밀도 = 26개).
이미 끝난 구성은 건너뛰므로, 추가 모델만 돌리려면 아래처럼 지정해도 됩니다.
```bat
python ksj.py run --target local --model exaone-4.0-1.2b
python ksj.py run --target local --model kanana-1.5-2.1b
```
- **창을 닫거나 꺼져도 다시 실행하면 끝난 문항은 건너뛰고 이어서 진행**합니다.
- 진행 상황: `python ksj.py status`
- 노트북 팁: 전원 연결, 제조사 앱에서 **성능 모드**, 쿨링 패드, Windows 업데이트 일시 중지,
  **설정 → 시스템 → 전원 → 화면 및 절전에서 '전원 연결 시 절전 모드: 안 함'**.

명령어로 직접 실행하려면:
```bat
.venv\Scripts\activate
python ksj.py run --target local
python ksj.py run --target local --model qwen3-4b
python ksj.py run --target local --quant Q4_K_M
python ksj.py run --target local --cleanup
```
위에서부터 차례로 전부 실행, 모델 하나만, 정밀도 하나만, 실행이 끝난 양자화 파일 삭제(디스크 절약)입니다.

## 4. Kaggle 에서 큰 구성 실행
1. https://www.kaggle.com → **Create → New Notebook** → File → **Import Notebook** → `cloud/kaggle_run.ipynb` 업로드
2. 오른쪽 설정: Accelerator **GPU T4 x2**, Internet **On**, Add-ons → Secrets 에 `HF_TOKEN` 추가
3. 첫 셀의 `REPO_URL` 이 이 저장소 주소인지 확인
4. **Save Version → Save & Run All (Commit)** — 브라우저를 닫아도 최대 12시간 실행
5. 끝나면 Output 탭에서 `cloud_results.zip` 다운로드 → 노트북의 `results\raw\` 폴더에 압축 해제
   (폴더 이름 예: `results\raw\qwen3-8b__F16\`)

> Kaggle GPU 사용량은 주당 약 30시간으로 제한됩니다. 한 번에 다 못 돌리면 `ONLY_MODELS` 로 모델을 나눠서,
> 또는 이전 버전 Output 을 Add Input 으로 붙이고 `PREV_RESULTS` 를 지정해 이어 돌리세요.

### 4-B. 터미널로 Kaggle 실행 (브라우저 클릭 없이)
맥/리눅스 터미널(또는 Windows cmd)에서:
```bash
git clone https://github.com/qorwoals-dev/korean-small-judge.git   # 처음 한 번
cd korean-small-judge && git pull
pip install kaggle
```
**인증 (처음 한 번)**: Kaggle 웹 → 오른쪽 위 프로필 → **Settings → API → Create New Token** →
받은 `kaggle.json` 을 `~/.kaggle/kaggle.json` 에 두고 `chmod 600 ~/.kaggle/kaggle.json`.
(CLI 2.x 라면 `kaggle auth login` 으로 브라우저 로그인도 됩니다.)
Kaggle 계정은 **전화번호 인증**이 되어 있어야 GPU·인터넷을 쓸 수 있습니다.

```bash
python cloud/kaggle_push.py --session 1     # Qwen3-8B F16  (토큰 불필요)
python cloud/kaggle_push.py --session 2     # Qwen3-8B Q8_0 (토큰 불필요)
python cloud/kaggle_push.py --session 3     # Llama-3.2-3B + Qwen3-4B F16 (HF_TOKEN 시크릿 필요)
python cloud/kaggle_push.py --session 4     # Gemma-3-4B F16 (HF_TOKEN 시크릿 필요)
python cloud/kaggle_push.py --status        # 진행 상태
python cloud/kaggle_push.py --download      # 끝난 세션 결과를 results/raw 에 풀기
```
세션 3·4는 처음 한 번 웹에서 그 노트북을 열어 **Add-ons → Secrets → HF_TOKEN** 을 연결한 뒤 다시 push 하세요.

## 5. 분석과 논문 반영
`run_analyze.bat` 을 더블클릭하면 판정 추출 방식 두 가지로 각각 분석합니다.

| 폴더 / 파일 | 내용 |
|---|---|
| `results\summary\strict\` | KUDGE 공식 형식(`[RESULT] N`, `[[A]]`)만 판정으로 인정 → **형식 준수까지 포함한 신뢰도** |
| `results\summary\robust\` | 출력 끝의 명시적 판정 표지(`**RESULT**: 3`, `Score: 4`, 끝의 `[3]`, `[Response A]` 등)도 인정 → **판단 능력 자체** |
| `results\summary\format_compliance.csv` | 구성·과제별 strict/robust 판정 실패율, 512토큰 잘림 비율 |
| `results\summary\robust_audit.md` | robust 로만 추출된 사례 표본 — 추출이 맞는지 사람이 확인하는 용도 |
| `results\summary\mitigation\` | **오류 분해**(형식 오류 vs 판단 오류)와 **개선 기법**(두 순서 일치 시 채택, 단계적 심판, 다수결) — 요약은 `mitigation.md` |

각 폴더 안의 파일:

| 파일 | 내용 |
|---|---|
| `tables.md` | 사람이 읽는 요약표 |
| `metrics.csv` | 구성별 전체 지표 + 95% 부트스트랩 신뢰구간 |
| `diff_vs_baseline.csv` | F16 대비 차이와 유의성(대응 부트스트랩) |
| `paper_tab_*.tex` | 논문 표 2·3·4 의 본문 행 |
| `fig_qwen3_pairwise.png`, `fig_qwen3_pairwise_pgfplots.tex` | 논문 그림 1 |
| `kudge_reference.csv` | KUDGE 원 논문의 대형 심판 결과 (논의용, 설정이 달라 직접 비교 주의) |

판정 실패 원인을 보려면 `python ksj.py inspect` → `results\summary\fail_samples.md`.

논문 원고는 `paper/main.tex` (Overleaf 용, XeLaTeX)에 있습니다.

---

## 지표 정의

| 지표 | 정의 |
|---|---|
| `pt_acc` | 점수형 정확도: \|심판 점수 − 인간 점수\| ≤ 0.5 인 비율. **판정 추출 실패는 오답** |
| `pt_acc_parsed` | KUDGE 방식: 판정 실패 문항을 빼고 계산 |
| `pt_acc_lenient` | (보조) `[RESULT]` 형식을 어겨도 "4점", "Score: 4" 등을 점수로 인정 |
| `pt_pearson` | 점수형 피어슨 상관 (판정 실패 제외) |
| `pa_acc` | 쌍대 비교 정확도: 원래 순서·뒤바꾼 순서 정확도의 평균 (실패=오답) |
| `pa_acc_orig_parsed` | KUDGE 방식: 원래 순서만, 실패 제외 |
| `pa_pc` | 위치 일관성: 두 순서에서 **같은 응답**을 고른 문항 비율 (실패=비일관) |
| `pa_first_pos` | 일관되지 않은 문항 중 두 번 다 **첫 번째 자리**를 고른 비율 (위치 편향 방향) |
| `pa_kappa` | 원래 순서 판정과 인간 판정의 Cohen's κ |
| `gap_easy` / `gap_hard` | Challenge 영어 정확도 − 한국어 정확도 |

## 실험 설정 (재현성)
- 프롬프트: KUDGE 공식 `judge_query` 를 **수정 없이** 사용, 각 모델의 채팅 템플릿 적용
- 디코딩: temperature 0, max_tokens 512, seed 42, `cache_prompt=false`
- Qwen3: `enable_thinking=false`
- 양자화: 모든 정밀도를 같은 F16 GGUF 에서 `llama-quantize` 로 생성 (imatrix 없음)
- 위치 편향: 쌍대 비교 문항마다 두 응답의 자리만 바꾼 프롬프트를 추가로 생성
- 기록: 각 구성 폴더의 `meta.json` 에 llama.cpp 버전, GGUF SHA-256, GPU, 서버 인자, 소요 시간 저장
- 참고: llama-server 의 동시 처리(`-np`)는 배치 구성에 따라 수치가 아주 미세하게 달라질 수 있습니다.
  완전한 결정성이 필요하면 `--parallel 1` 로 실행하세요(대신 느려집니다).

## 폴더 구조
```
ksj.py                명령 진입점 (python ksj.py --help)
ksjlib/               코드 (data, build, server, runner, analyze, parse, setup_llamacpp)
configs/              실험 설정, 모델 목록, llama.cpp 버전 고정 파일
cloud/                Kaggle 노트북, Linux 실행 스크립트
paper/                논문 원고 (Overleaf)
third_party/kudge/    KUDGE 원 논문 결과(참고용) + MIT 라이선스
results/raw/          원시 결과 (git 에 안 올라감 → Google Drive 등에 꼭 백업!)
results/summary/      분석 결과 (커밋 가능)
```

## 문제 해결
| 증상 | 해결 |
|---|---|
| `시작하지 못했습니다(대개 VRAM 부족)` | 자동으로 동시 처리 수를 줄여 재시도합니다. 그래도 안 되면 그 정밀도를 `cloud_quants` 로 옮기세요. |
| `cudart64_*.dll 을 찾을 수 없음` | `python ksj.py setup --force` 로 다시 설치 |
| Llama/Gemma 다운로드 401·403 | 1-2 의 라이선스 동의·토큰 등록 확인 |
| GitHub API rate limit | 1시간 뒤 재시도, 또는 `set GITHUB_TOKEN=...` |
| setup 이 Windows CUDA 빌드를 못 찾음 | **수동 설치**: [llama.cpp Releases](https://github.com/ggml-org/llama.cpp/releases) 에서 `llama-bXXXX-bin-win-cuda-12.x-x64.zip` 과 `cudart-llama-bin-win-cuda-12.x-x64.zip` 을 받아 `tools\llama.cpp\bin\` 에 풀고 `python ksj.py setup --tag bXXXX` |
| Windows Defender 경고 | llama.cpp 공식 릴리스 파일인지 확인 후 허용 |
| 디스크 부족 | `python ksj.py run --target local --cleanup` (양자화 파일은 실행 후 삭제, F16 원본은 유지) |

## 출처·라이선스
- KUDGE 데이터·코드: Son et al., "LLM-as-a-Judge & Reward Model: What They Can and Cannot Do", arXiv:2409.11239 (MIT License)
- llama.cpp: MIT License
- 각 심판 모델은 해당 모델의 라이선스를 따릅니다 (EXAONE 3.5 는 비상업적 연구용 라이선스).
- 이 저장소의 코드: MIT License (`LICENSE`)
