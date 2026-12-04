# Phase 12.3 — 다언론 교차검증

2026년 12월 1일 KST에 CLI와 실제 Chrome의 UPDATE NEWS 버튼으로 Live를 각각 한 번 실행했다. 두 진입점은 동일한 14개 노드 LangGraph, 체크포인트, 디스크 예산 및 실행 잠금을 사용한다. 기존 공식 발표 브리핑과 편집 뉴스 6건, 이전 평가, 디자인과 다섯 화면을 보존했다. 이번 UPDATE NEWS의 분석 우선 경로는 언론 군집이다.

## 실제 결과

| 항목 | CLI | Chrome |
| --- | ---: | ---: |
| 정제·확장 후 뉴스 메타데이터 | 89 | 87 |
| 전체 발견 / 언론 분석 후보 선정 | 7 / 3 | 5 / 1 |
| 집중 검토 사건 | 1 | 1 |
| 제목 기반 사건 후보(시드 포함) | 22 | 22 |
| 매체 / 공급자 소재국 표기 확인 | 21 / 5 | 21 / 5 |
| 실제 분석 허가를 확인한 기사 | 0 | 0 |
| OpenAI 기사 분석 / 프레이밍 분석 | 0 / 0 | 0 / 0 |
| 확인된 독립 원천 / 추출 진술 | 0 / 0 | 0 / 0 |
| 일치 공식 발표 자동 확보 | 0 | 0 |
| Level 0 / 1 / 2 / 3 | 1 / 0 / 0 / 0 | 1 / 0 / 0 / 0 |
| 신규 발행 / 갱신 | 0 / 0 | 0 / 0 |
| 실행 시간 | 34.988초 | 19.175초 |

두 실행의 집중 사건은 **파키스탄의 사우디아라비아 병력 파견 발표 관련 보도**다. 제목 기반 재검색에는 발행 시각, 행위자, 장소 및 임베딩을 적용했다. Chrome 실행에서 후보 81건 중 시드를 제외한 21건이 제목 검사 기준을 충족했다(25.9%). 시드를 포함한 22건 중 실제 승인 자료는 0건이었다(0/22). 최초 CLI 로그의 `identity_passed`에는 시드가 포함됐고 Chrome 실행부터 제외했다. 제목 통과는 사건 최종 확정이나 독립 원천 확인을 뜻하지 않는다. [Al Jazeera 보도](https://www.aljazeera.com/news/2026/11/29/pakistan-sends-troops-to-saudi-arabia-to-boost-defences-against-houthis) · [AP 보도](https://apnews.com/article/581f201c5b710f57282ba1965c81b68a)

직접 RSS 후보는 NPR(미국), Al Jazeera English(카타르)다. NewsAPI.ai 후보에는 The Defense Post, The Spokesman Review, POLITICO, NewsBytes, Firstpost, mereja.com 등이 있었다. 전체는 `media_coverage.csv`에 남겼다. 5개 소재국은 공급자 메타데이터의 비어 있지 않은 값으로 집계했다. 이 표에는 검증되지 않은 분류와 미확인 항목이 있어 국가 입장이나 독립성을 판단하는 데 사용하지 않는다.

별도 공개 출처 확인에서 AP는 파키스탄 군의 발표를 보도했고 Al Jazeera 기사에는 AFP 공동 바이라인이 있었다. 파키스탄 국영 라디오는 파견 배웅 행사를 전했다. 이 관찰은 자동 실행에서 확보한 권한 검증 본문과 구분한다. 같은 군 발표의 인용, 파견 계획과 배웅 행사, 실제 파견 완료는 각각 다른 진술이므로 합산하지 않았다. 실제 공통 지지·상충 진술과 원천 그룹의 확정은 0건이다. 인용 연결률과 의미적 지원 검토율은 평가 대상이 없어 미산출이다. [AP 보도](https://apnews.com/article/581f201c5b710f57282ba1965c81b68a) · [Al Jazeera 보도](https://www.aljazeera.com/news/2026/11/29/pakistan-sends-troops-to-saudi-arabia-to-boost-defences-against-houthis) · [Radio Pakistan](https://www.radio.gov.pk/29-11-2026/send-off-ceremony-held-for-pakistan-army-troops-proceeding-to-ksa)

## 구현과 경계

- 일반 사건 순위와 별도로 기존 군집의 매체·소재국·기사 수 및 허용된 분석 범위로 최대 세 후보를 정렬하고 첫 사건을 집중 검토한다.
- 사건 중심 NewsAPI.ai 검색과 기존 발행처를 제외한 최대 두 차례 보강, 공식 목록 검색을 연결했다. 공식 접근에서는 유럽이사회 robots.txt의 403을 존중했다. 다국어 질의와 언론사별 전문 검색 커넥터는 추가하지 않았다.
- NewsAPI.ai는 무료 평가 범위의 메타데이터 검색으로 제한했다. 권한이 미확인인 기사 본문 및 제목은 OpenAI에 전송하지 않았다. 직접 RSS 텍스트는 발행자 및 자료 범위별 처리가 허용된 경우에만 기존 Phase 07 모듈에 전달한다. 신규 본문 수집 커넥터는 구성하지 않았다. [NewsAPI.ai 체험 범위](https://help.newsapi.ai/how-does-the-free-trial-work/)
- Phase 08의 진술 정규화, 시제·시점·부정 검토 및 분류를 재사용한다. 명시적 통신사 및 동일 발언 주체는 공통 원천으로 묶고, 본문이 없는 후보의 원천은 미확인으로 남긴다. 독립 관측 채택에는 정확한 URL과 근거 범위에 묶인 확인 기록이 필요하다. 이번 실행에는 그러한 기록이 없었다.
- 복수 독립 원천이 같은 핵심 진술을 지지하는 경우에만 Phase 09의 검증된 문형과 한국어 번역 검수로 전달한다. 지원 문형은 기존 회동 템플릿으로 제한된다. 실제 Level 2와 신규 사건 한국어 발행은 검증되지 않았다. 기존 뉴스에는 새 결과를 덮어쓰지 않았다.
- MEDIA LENS와 THE EVIDENCE에 실제 후보와 보류 사유가 로컬 연구 보기로 표시된다. 실제 기사 프레이밍/원천 그래프는 확보된 근거가 없어서 생략했다. 브리핑 캡처에는 기존 Level 1임을 파일명에서 드러냈다.

두 Live 실행을 합쳐 NewsAPI.ai 10회, OpenAI·GNews·Tavily 0회다. 유료 LLM 추정 비용은 USD 0이며 NewsAPI.ai 청구 금액은 확인하지 않았다. 공식 자료 요청, 실패 및 RSS 결과는 실제 실행 로그에 별도로 남겼다. RSS 목록에는 출처별 정제 전 반환 건수를 기록하며 요청 단위 개수는 기존 수집기 집계의 한계로 별도 표시하지 못했다.

## 산출물 및 실행

- `data/processed/multi_source_verification/2026-12-01/`의 JSON 12종 및 실행 ID별 파일
- `outputs/evaluation/multi_source_verification/2026-12-01/`의 CSV 7종, 소재국·매체 분포, 수집 퍼널 및 생성 수준 차트
- `notebooks/13_multi_source_cross_verification.ipynb`의 코드 셀 15개 실행. 재실행은 저장 기록만 사용한다.
- `outputs/screenshots/phase12_3/` 실제 Chrome 결과. 프레이밍·새 Level 2 증거 화면은 실측 결과가 없어 생성하지 않았다.

```bash
# 프로젝트 루트에서 실행
PYTHONPATH=src:. .venv/bin/python -m streamlit run app.py --server.address 127.0.0.1 --server.port 8505
```

Phase 12.4에서 기존 6건 보존, 예산 차단, 검증 실패와 복구 경로의 안정성은 점검할 수 있다. 실제 다언론 프레이밍과 Level 2를 안정성 검증 대상으로 삼으려면 출처별 사용 권한 및 독립적인 본문 근거 확보가 선행되어야 한다.
