# NO OTHER LAND

**BEYOND THE HEADLINES.**\
One event. Multiple perspectives. Evidence first.

중동 분쟁 관련 뉴스에서 사건 후보를 찾고 매체별 표현, 정보의 원천, 진술별 근거를 비교하는 대학 연구용 로컬 앱입니다. 동명의 다큐멘터리 또는 제작진과 공식 관계는 없습니다.

## 실행

검증 환경은 macOS arm64와 Python 3.11.11입니다. 새 클론의 프로젝트 루트에서 가상환경을 만들고 네 의존성 파일을 함께 설치합니다. 고정 버전은 검증에 사용한 환경을 기준으로 합니다. 패키지 설치에는 패키지 인덱스 연결 또는 해당 환경용 로컬 휠이 필요합니다.

```bash
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -r requirements-streamlit.txt -r requirements-langgraph.txt -r requirements-event-discovery.txt
PYTHONPATH=src:. .venv/bin/python -m streamlit run app.py --server.address 127.0.0.1 --server.port 8508 --browser.gatherUsageStats false
```

[로컬 앱](http://127.0.0.1:8508)은 저장소에 포함된 편집 브리핑을 표시하며, 새 클론에서도 API 키 없이 다섯 메뉴를 열 수 있습니다.

| 실행 범위 | 필요한 데이터와 환경 |
| --- | --- |
| 기본 화면과 편집 브리핑 | 설치된 Python 의존성과 저장소의 `configs/`, `assets/` |
| 보관된 자동 뉴스, 연구 사건, 실험 결과 및 Replay | 프로젝트의 기존 `data/processed/` 및 `outputs/` 연구 산출물. 이 자료는 Git에서 제외되며, 자료가 없는 환경에서는 해당 화면의 연구 데이터와 기록된 Replay 결과가 제공되지 않습니다. |
| 기존 225개 회귀 테스트 전체 | 기존 로컬 환경에서 **225/225** 통과, 공개 파일만 복사한 환경에서 **218/225** 통과했습니다. 나머지 7개는 Git에서 제외한 연구 자료에 의존합니다. Replay·체크포인트·인용 4개, 보관 사건 UI 1개, 기존 분석 로그 1개, Tavily 기사 후보 메타데이터 및 차트 1개는 해당 `data/raw/`, `data/processed/`, `outputs/logs/` 자료가 없으면 실패 또는 오류로 표시됩니다. |
| Live 뉴스 갱신 및 외부 모델 실험 | 명시적 실행, 해당 공급자 연결과 이용 조건 확인, 기능에 맞는 API 키. 모델 기반 사건 군집화에는 로컬 MiniLM 디렉터리 `.venv/models/all-MiniLM-L6-v2`가 필요합니다. |

Live에 필요한 자격증명은 `.env.example`을 참고해 Git에서 제외되는 로컬 `.env`에 설정합니다. `NEWSAPI_AI_KEY`와 `OPENAI_API_KEY`는 해당 외부 기능에 사용되며, `GNEWS_API_KEY`와 `TAVILY_API_KEY`는 이전 실험용입니다.

```bash
PYTHONPATH=src:. HF_HUB_OFFLINE=1 .venv/bin/python -m unittest discover -s tests -q
```

노트북은 저장된 실험 기록으로 열람할 수 있습니다. 노트북 셀의 재실행에는 개별 실험의 로컬 입력이나 외부 서비스가 필요할 수 있습니다.

## 처리 구조

RSS와 뉴스 API 메타데이터 → 날짜·URL·관련성 정제 → MiniLM·TF-IDF 군집 → 일반 순위와 분석 우선순위 → 상세 조회 → 기사별 권한 검사 → Track A 프레이밍 / Track B 근거 및 진술 교차검증 → 조건부 보강 → 한국어 브리핑·Citation 검사 → 로컬 피드. 공개 라이선스 분기는 기사별 이용 조건을 우선 확인한 다음 군집화한다. 표시 가능한 근거가 없는 결과는 피드 갱신을 보류한다.

- **Live**는 명시적 UPDATE NEWS 또는 연구 실행에서 요청을 예약한다. 일반 갱신과 공개 라이선스 연구 실증은 각 단계의 저장 예산 안에서 실행된다.
- **Replay**는 저장된 연구 입력으로 LangGraph를 재현한다. 메모리 체크포인터와 SQLite 재개는 Replay에서 검증했다. Live 임시 본문은 프로세스 종료 후 복원할 수 없다.
- **Synthetic**은 통제된 가상 사건이다. 앱의 모델 도구 실험을 실행하면 설정한 OpenAI를 사용할 수 있다. 이번 최종 검증에서는 기존 합성 평가 기록과 오프라인 테스트만 사용했다.

`app.py`와 `dashboard/`는 다섯 화면, `src/`와 `prompts/`는 수집·분석·검증, `configs/`는 출처와 목적별 권한, `tests/`는 회귀 테스트다. `notebooks/`의 01–06은 환경·수집·발견, 07–11은 분석·검증·평가, 12–16은 앱·실제 실험·최종 안정성을 다룬다. `data/`는 로컬 처리 자료, `outputs/`는 평가·로그·화면, `docs/`는 연구 기록, `references/`는 참고 자료다.

원문 보관, 일시 처리, 외부 전송, 파생물 표시를 독립 판정한다. 무료 공급자 본문의 비공개 로컬 평가 결과는 앱 공개용 비교와 분리한다. Level 0은 근거 부족, Level 1은 귀속한 원천에 한정, Level 2는 동일한 핵심 진술에 대한 복수 확인 독립 원천의 지지, Level 3은 충분한 검증 근거를 포함한 상세 브리핑이다.

실제 뉴스 6건 중 자동 생성은 공식 발표 기반 2건이다. Phase 12.3.1은 공급자 후보 22건에서 5건의 부분 본문을 얻어 비공개 로컬 분석을 실행했다. 실제 다언론 LLM 프레이밍, 복수 독립 원천이 지지한 실제 진술, Level 2 발행까지는 실증하지 못했다. 통제 평가에서 확인한 Level 2 경계는 합성 데이터의 결과다.

[최종 검증](docs/final_integration_validation.md) · [프로젝트 요약](docs/final_project_summary.md) · [연구 파일 인덱스](docs/research_artifact_index.md) · [디자인](docs/design_system.md)
