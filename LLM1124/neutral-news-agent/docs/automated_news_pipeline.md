# Phase 12.2 — Automated News Pipeline

NO OTHER LAND의 FRONT PAGE에서 UPDATE NEWS를 누르면 최신 언론 메타데이터와 공식 발표를 자동 탐색하고, 동일 실행 ID로 근거 검색부터 로컬 발행까지 기록한다. 별도 사건명·원문 입력 없이 완료된다. Phase 12.1의 검토 뉴스 네 건, 여섯 화면, 기존 워드마크·컬러·Hero 및 합성 평가 자료를 보존했다.

## 수집, 권한 및 검증

- 기존 RSS와 NewsAPI.ai 수집, URL 중복 정리, MiniLM 사건 군집과 기존 우선순위 점수를 재사용했다. 언론 군집은 발행일 기준 후보로 관리한다. 공식 발표는 공개 API가 반환한 최초 게시 시각을 확인해 발표 자체를 하나의 사건으로 처리한다.
- `configs/source_registry.yaml`은 자동 수집, 로컬 처리, 외부 전송, 원문 저장, 파생물, 로컬·공개 표시 권한을 구분한다. GOV.UK의 FCDO 보도자료는 첫 게시 시각과 게시 경로를 확인하고 발행 기관이 작성한 첫 문단 범위로 제한한다. OGL 귀속을 표시한다. 공동 보도문, 인용문과 제3자 표시가 있는 자료에는 해당 규칙을 적용하지 않았다. [검색 API](https://docs.publishing.service.gov.uk/repos/search-api/using-the-search-api.html) · [Content API 이용 조건](https://content-api.publishing.service.gov.uk/) · [GOV.UK 이용 조건](https://www.gov.uk/help/terms-conditions)
- OCHA와 UNIFIL 목록은 본 실행에서 조회됐다. OCHA는 자동 생성에 사용할 파생 권한이 제한돼 참조 검색 범위로 사용했고, UNIFIL은 파생·전송 권한 미확인으로 본문 생성에 사용하지 않았다. 유럽이사회는 robots.txt 요청 403에서 중단했다. 별도 이용 조건 확인이 남은 출처는 목록에 등록하고 자동 처리 권한을 미확인 상태로 두었다. [OCHA 약관](https://www.ochaopt.org/page/terms-use) · [UN 약관](https://www.un.org/en/about-us/terms-of-use/) · [유럽이사회 저작권](https://www.consilium.europa.eu/en/about-site/copyright/)
- 지역·행위자·행동어와 보도일을 함께 비교한다. 제목 유사도만 있는 자료는 후보로 남겨 표시 가능한 근거 카드나 독립 원천으로 계산하지 않는다. 초기 검색 이후 사건당 최대 두 번 다른 쿼리를 사용한다. 추가 검색이 성공하지 않아도 다른 사건은 계속 처리한다.
- Phase 07 로컬 규칙은 허용된 공식 발표 발췌에 적용한다. Phase 08 분류기는 발행 주체와 발췌를 귀속 근거로 처리한다. Phase 09는 선택된 근거의 ID, 제목·본문, 출처 링크 일치를 검증한다. Function Calling은 로컬 근거 카드 도구를 호출하고 Structured Outputs는 허용된 ID로 렌더링할 문장을 고른다. 이 실행의 브리핑은 영어 발표 발췌와 한국어 출처 안내를 제공한다. 독립 원천이 부족해 Level 2·3은 생성하지 않았다.

## Live 결과

| 지표 | Chrome 최초 자동 발행 | 동일 모듈 CLI 재실행 |
| --- | ---: | ---: |
| 기사 메타데이터 | 43 | 45 |
| 발견 후보 / 선택 사건 | 5 / 3 | 5 / 3 |
| 일치 공식 참조 / Evidence Card | 2 / 2 | 2 / 2 |
| 확인된 독립 원천 | 0 | 0 |
| 실제 LLM 실행 성공 / 검증 캐시 재사용 | 2 / 0 | 0 / 2 |
| Level 0 / 1 / 2 / 3 | 1 / 2 / 0 / 0 | 1 / 2 / 0 / 0 |
| 신규 / 변경 / 중복 유지 | 2 / 0 / 0 | 0 / 0 / 2 |
| 실행 시각 KST | 23:37 | 23:41 |
| 실행 시간 | 29.915초 | 11.802초 |

최초 실행 ID는 `f39aaf81b6524e49b9e5a641acb7cfbb`다. 선택 3건 중 2건을 처음부터 자동으로 발행했다. 자동 브리핑 및 신규 발행 성공률은 각각 66.7%다. 두 건 모두 공식 발표 탐색에서 발견했다. 언론 군집 한 건은 동일 사건을 지지하면서 발행에 사용할 근거를 확보하지 못했다. CLI 재실행은 `b7de344be403405fb3c148b7df567103`으로, 동일한 두 발표의 브리핑을 다시 검증하고 중복 추가하지 않았다. 완료된 두 실행의 평균은 20.859초다. 이 표본의 관측값은 일반화된 성능 추정치로 사용하기 어렵다.

- **11월 30일 영국의 가자 팔레스타인 난민 추가 지원 발표**. 영국 외교부는 외교장관이 런던에서 UNRWA 사무총장 대행을 만나는 가운데 새로운 팔레스타인 지원 패키지를 발표했다고 밝혔다. [영국 외교부 발표](https://www.gov.uk/government/news/uk-commits-new-support-for-palestinian-refugees-as-winter-floods-hit-gaza)
- **11월 27일 영국의 시리아 교육 지원 발표**. 영국 외교부는 분쟁으로 이주한 아동을 돕는 영국 지원 프로그램을 통해 시리아 북서부에서 아동 100만 명 이상이 교육 지원을 받았다고 밝혔다. [영국 외교부 발표](https://www.gov.uk/government/news/uk-education-support-in-syria-reaches-one-million-children)

브라우저 탐색 중 렌더링이 먼저 전환돼 완료 기록을 남기지 못한 시도의 NewsAPI.ai 예약 2회도 누적 예산에 포함했다. 완료된 두 실행은 각각 NewsAPI.ai 2회와 공식 조회 HTTP 17회(실패 1회, 후속 접근 보류 1회)를 기록했다. 접근성 점검 조회는 별도이고, 전체 유료 API 예산 파일은 NewsAPI.ai 6회, OpenAI 4회, GNews 0회, Tavily 0회를 기록했다. OpenAI 입력 933토큰, 출력 108토큰, USD 0.00118575 추정이다. NewsAPI.ai 실제 금액 청구는 확인되지 않았다. [OpenAI 가격](https://developers.openai.com/api/docs/models/gpt-5.4-mini)

## 구현 및 검증

기존 13개 노드의 연구·합성 경로를 보존했다. 신규 UPDATE NEWS는 기존 수집·군집·스키마·분석·생성 함수를 묶은 14개 노드 LangGraph다. 순위와 공식 검색을 명시하고, 근거 부족에 따라 추가 검색을 한 노드 안에서 최대 두 라운드 실행한다. 이 분기는 검색 후보를 추가하며 같은 공식 발행처 인용을 독립 원천으로 승격하지 않는다. 생성 재시도 대신 검증 가능한 추출식 템플릿 또는 보류로 처리한다. 체크포인트는 노드 기록·ID·카운트만 보관하며, 작업 메모리에 원문 발췌를 유지한다. 잠금과 디스크 예산으로 UPDATE NEWS, FIELD LAB Live 및 CLI의 동시 실행과 중복 과금을 제한한다. 피드 머지는 검증된 결과만 원자적으로 반영한다.

- 오프라인 테스트 199개 통과(기존 192개, 신규 7개).
- Notebook 15개 코드 셀 실행. 실제 저장 실행을 읽으므로 재실행 시 API 요청이 없다.
- Chrome에서 UPDATE NEWS, 진행 표시, 피드, 문장 인용, 비교, 근거와 FIELD LAB을 캡처했다. 자동 사건의 MEDIA LENS에는 공식 발표의 분석 범위가 표시된다. 비교할 수 있는 복수 언론 기사 본문과 독립 원천은 확보되지 않았다.
- 결과 위치는 `data/processed/automated_pipeline/2026-11-30/`, `outputs/evaluation/automated_pipeline/2026-11-30/`, `outputs/logs/automated_pipeline_runs/`, `outputs/screenshots/phase12_2/`다.

```bash
# 프로젝트 루트에서 실행
PYTHONPATH=src:. .venv/bin/python -m streamlit run app.py --server.address 127.0.0.1 --server.port 8503
```

Phase 12.3에서 검토할 핵심은 언론 군집과 같은 사건을 다룬 사용 허가 자료를 확보해 독립 원천 단위로 지지를 확인하는 것이다. 이번 완료 기준 중 자동 Level 1 발행은 충족했고 Level 2 추가 목표와 자동 사례의 복수 언론 본문 비교는 미충족이다.
