# KUDGE 원 논문 저장소의 결과 (참고용)

- 출처: https://github.com/guijinSON/kudge (commit `09e13166f9f6a227cabaf82b177342a53c507d40`), MIT License (`LICENSE` 참고)
- 논문: G. Son, H. Ko, H. Lee, Y. Kim, S. Hong, "LLM-as-a-Judge & Reward Model: What They Can and Cannot Do", arXiv:2409.11239, 2024.
- `reference_results.csv` 는 위 저장소 `report/<모델>/*_results.csv` 를 한 표로 모은 것이다.
  - `*_first`: 첫 실행 결과, `*_final`: 판정 실패 문항을 최대 2회 다시 생성한 뒤의 결과
  - 정확도(`pa_acc`, `pt_offby05`)는 **판정 실패 문항을 제외하고** 계산된 값이다.
  - 원 논문은 vLLM, temperature 0.3, 채팅 템플릿 없이 원문 프롬프트를 입력했다.
    본 실험(llama.cpp, temperature 0, 채팅 템플릿 적용)과 설정이 다르므로 **직접 비교할 때 주의**해야 한다.
