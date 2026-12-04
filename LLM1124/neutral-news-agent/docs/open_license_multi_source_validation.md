# Phase 12.3.2 — Open-License Multi-source Validation

2026년 12월 1일 KST. 기사 이용 범위를 우선 확인하는 실증 분기를 기존 UPDATE NEWS와 14개 노드 LangGraph에 연결했다. FRONT PAGE의 연구 보기에서 공개 라이선스 연구 실증을 선택하면 이 경로를 실행한다. 일반 갱신과 기존 뉴스 순위는 기존 경로를 유지한다.

## 출처와 권한

| 매체 | 확인 결과 | 저장한 날짜 있는 기사 메타데이터 |
| --- | --- | ---: |
| Global Voices | 자체 창작물 CC BY 3.0 기본 적용. 예외와 외부 게재물·미디어는 원출처를 확인해야 한다. 자동 기사 검사에서는 승인하지 않았다. | 2 |
| openDemocracy | 기사별 CC 표기를 요구한다. 가자지구 침수 의견 기사의 CC BY-NC 4.0과 필자 Amina Khanom은 공개 페이지에서 직접 확인했다. 실행 당시 수집 파서가 필자를 읽지 못해 해당 기사도 자동 사용에서 보류됐다. | 4 |
| Middle East Monitor | 자체 텍스트에 CC BY-NC-SA 4.0이 표시될 수 있다. 통신사 공급·사진 등 예외는 별도다. 확인한 가자지구 구호기관 공격 기사에는 Anadolu 출처가 표시됐다. | 4 |
| Common Dreams | 외부 재게재를 제외한 자료의 CC BY-NC-ND 3.0 조건을 확인했다. 원문 게시 허가를 외부 처리나 한국어 파생 표시 허가로 확대하지 않았다. | 0 |
| Democracy Now! | 자체 프로그램 전사문은 CC BY-NC-ND 3.0. 외부 콘텐츠와 파생 이용은 구분했다. 실행의 주제 목록은 robots 검사에서 보류됐다. | 0 |
| The Conversation | 미국 재게시 안내는 CC BY-ND 조건과 번역 승인 요건을 제공한다. 직접 자동 수집에 쓰지 않았다. | 0 |

[Global Voices 재이용](https://globalvoices.org/about/global-voices-attribution-policy/) · [Global Voices 편집 AI 정책](https://globalvoices.org/about/global-voices-policy-on-ai/) · [openDemocracy 재이용](https://www.opendemocracy.net/syndication/) · [openDemocracy 기사별 라이선스와 필자](https://www.opendemocracy.net/flooding-gaza-uk-government-burnham-offer-palestinians-asylum-route/) · [Middle East Monitor 기사별 라이선스·통신사 표기](https://www.middleeastmonitor.com/20261128-doctors-without-borders-denounces-israeli-strike-on-gaza-clinic/) · [Common Dreams 재게시](https://www.commondreams.org/republish-our-work) · [Democracy Now! 전사문 조건](https://www.democracynow.org/get_involved/spread_the_word/reprint_transcripts) · [The Conversation 재게시](https://theconversation.com/us/republishing-guidelines)

일반 라이선스와 별개로 기사별 링크, 저작자, 원출처, 조건 충돌을 확인한다. 같은 공개 페이지에 포함된 다른 라이선스나 통신사 표기는 보수적으로 보류한다. 기사 원문 복사본을 저장하지 않았다. NC와 SA 조건은 로컬 비상업 연구 실증과 저작자·원문·라이선스 표기 범위에서만 평가한다. 국제기구 및 정부 자료를 언론사 집계에 포함하지 않았다. 기존 보조 근거 경로는 보존했으며 이번에 선정된 사건이 없어 새 공식 근거는 조회하지 않았다.

## 실측 결과

실행 ID `658336b149934bc7ac88c714851086db`. 날짜가 확인된 실제 기사 메타데이터는 10건이다. 수집된 표본에 대해 7일, 30일, 90일 시간창에서 기존 사건 가드와 TF-IDF·MiniLM 군집 검사를 적용했다. 이 검색은 소수 공식 목록의 표본을 다루며 각 기간의 전수 검색은 아니다. 같은 사건 기준을 통과한 매체 조합은 0건이었다. 자동 기사별 권한 확인은 0/10이고 외부 LLM 처리 가능, 파생 표시 가능, 선정 사건, 실제 LLM 또는 로컬 프레이밍 결과 모두 0건이다. 진술·독립 원천·CORROBORATED·신규 브리핑·신규 발행은 0건이다. 인용 연결률은 비교 대상이 없어 산출하지 않았다.

첫 실행은 HTTP 40회를 사용한 뒤 출처 국가 필드명 불일치로 결과 저장 단계에서 중단됐다. 필드를 수정한 재실행은 HTTP 20회, 9.736초에 완료됐다. 프로젝트 전용 누적 HTTP 예산은 60/60이다. 브라우징 도구의 출처 정책 검토는 이 코드 실행 원장과 별도다. NewsAPI.ai·OpenAI·GNews·Tavily는 각각 0회, 추정 API 비용 USD 0이다. 재실행 내 유효 요청은 HTTP 200이었고 robots 보류는 별도 기록했다. 예산 소진 후 저작자 파서를 구조화 기사 메타데이터도 읽도록 보완하고 오프라인 테스트했다. 이 수정 이후 원격 재수집은 하지 않았다.

MEDIA LENS와 THE EVIDENCE에 실제 보류 상태를 표시했다. 기존 뉴스 6건, 디자인, 메뉴 5개를 Chrome에서 확인했다. 신규 프레이밍·관계도·Level 2 화면은 확인할 결과가 없어 생략했다. 일반 경로와 실증 분기의 UI 연결은 코드에 반영했고, 실제 통합 실행은 앱과 같은 진입점을 로컬 CLI에서 호출했다. Chrome에서는 저장된 결과를 검증했다.

## 평가와 산출물

- **Minimum Success 달성.** 6개 출처의 이용 정책과 기사별 권한 검사, 실제 수집 및 기존 사건 군집 방식을 실행했다.
- **Target Success 미달.** 동일 사건에서 권한이 확인된 두 언론사의 자료와 실제 OpenAI 분석을 확보하지 못했다.
- **Extended Success 미달.** 확인된 독립 원천, CORROBORATED 진술, 신규 한국어 Level 2 브리핑은 없다.
- 테스트 218개 통과. Notebook 코드 셀 14개 실행. 저장 기록으로 재실행할 수 있다.
- 처리 JSON 11종, 평가 CSV 7종, 출처 가용성과 수집 퍼널 그래프를 각각 `data/processed/open_license_validation/2026-12-01/`, `outputs/evaluation/open_license_validation/2026-12-01/`에 저장했다.
- Phase 12.4에서는 앱 보존, 예산 경계, 실패 복구를 검증할 수 있다. 실제 다언론 또는 Level 2 검증은 이번 자료로 완료되지 않았다.

```bash
# 프로젝트 루트에서 실행
PYTHONPATH=src:. .venv/bin/python -m streamlit run app.py --server.address 127.0.0.1 --server.port 8507
```
