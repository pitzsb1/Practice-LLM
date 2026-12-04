# Phase 12 Streamlit 앱과 통합 검증

NO OTHER LAND는 루프백에서 실행하는 6페이지 연구 프로토타입이다. `app.py`가 화면을 구성하고, `dashboard/data_loader.py`가 사건 ID로 보관 자료를 연결한다. `permissions.py`가 브리핑·제목·링크 표시 조건을 적용한다. 연구 보기에는 표시 가능한 메타데이터와 집계가 표시되고, 브리핑과 인용 링크는 해당 문서에 명시적 표시 허가가 있어야 화면에 전달된다. 공개 보기의 뉴스 로더는 공개 산출물에서 허가된 항목만 읽고, 연구 사건 세부 파일을 조회하지 않는다. 연구 보기 토글은 로컬 화면의 스코프이며 사용자 인증으로 쓰지 않는다.

| 페이지 | 기능 |
| --- | --- |
| FRONT PAGE | 타이포그래피 Hero, 두 페이지 이동 버튼, V2 사건 발견 집계, 공개 목록과 연구 사건 인덱스 |
| THE BRIEFING | 사건 및 레벨, 확인 정보, 검증 한계, 허용된 브리핑과 문장별 출처 링크 |
| MEDIA LENS | 매체·소재국·원천 인덱스, 프레임 신호·귀속·불확실성 집계 및 TF-IDF Heatmap |
| THE EVIDENCE | 상태별 진술 수와 필터, 진술 상세, AP 재배포 연결 및 별도 중복·독립성 미확인 집계 |
| FIELD LAB | Replay / Live / Synthetic, 실행 및 예산 집계, 실제 노드 경로, 종료 사유, 설계 분기와 로그 |
| METHODOLOGY | 설계 흐름, Phase 11 합성 기준선·보존율 비교, 원천 반복·ablation·라우팅, Phase 10 시간과 비용, 연구 한계 |

공개 목록은 0건이다. 이전 Replay는 Level 1이지만 본문과 제목의 표시 권한이 미확인이어서 연구 화면에서도 해당 문장과 기사 URL을 숨긴다. THE EVIDENCE의 AP 재배포 6건, 중복 의심 1건, 독립성 미확인 3건은 원천 CSV에서 불러왔다. 근거 원장은 63개 원자 기록과 54개 군집, 단일 원천 지지 기록 10개와 고유 지지 진술 1개를 구분한다. 랜딩의 사건 발견 집계는 별도의 V2 스냅샷에서 읽고, 해당 Replay 사건의 진술 수와 섞지 않는다.

FIELD LAB은 클릭에서만 기존 LangGraph 실행기를 호출한다. Replay는 새 실행 결과를 세션에 유지하고, Live와 Synthetic은 각각 기존 계정 한도 및 호출 예산을 사용한다. Python 프로세스 단위 잠금으로 동시 실행을 거부한다. Phase 12에서 기존 실행기의 출력 경로를 선택적으로 지정하는 인자 하나를 추가했다. UI 실행은 고유한 `outputs/dashboard_runs/` 하위 디렉터리를 사용한다. 기본 호출자의 기존 저장 경로와 보관 자료는 동일하다.

## 실행 및 검증

```bash
# 프로젝트 루트에서 실행
.venv/bin/python -m pip install -r requirements-streamlit.txt
.venv/bin/python -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501
PYTHONPATH=src:. .venv/bin/python -m unittest discover -s tests -q
```

Streamlit 1.67.0의 실제 루프백 서버를 시작했다. Chrome에서 6개 페이지를 1440px와 390px로 검증했고, 데스크톱 캡처 6장은 `outputs/screenshots/`에 저장했다. Streamlit AppTest로 실제 Replay 버튼과 세션 보존, 검증 필터, 표시 허가된 테스트 레코드의 Citation 링크, 공개 전환 시 연구 로더 차단, Live 예산 사용과 동시 실행 잠금을 확인했다. 현재 실제 브리핑 링크는 표시 제한으로 보류되어 링크 작동은 허가된 가상 레코드에서 검사했다. Live/Synthetic의 실제 API 호출은 이 단계에서 수행하지 않았으며 보관된 Phase 10 기록을 통해 화면 통합을 확인했다. 이번 검증의 뉴스·OpenAI API 요청과 추가 비용은 0이다.

검증 결과는 `outputs/logs/final_integration_verification.json`에 있다. 외부 공개 배포는 수행하지 않았다.
