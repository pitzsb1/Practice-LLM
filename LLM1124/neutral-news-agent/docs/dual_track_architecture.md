# Phase 06: Dual-Track Evidence Architecture

최신 뉴스 수집 → 군집화 → 순위 → 사건 확장 → **Track A / Track B 근거 확보 → 범위 제한 프레이밍 분석**을 구현했다. 후속 계획은 교차검증 → NeuS-inspired 중립적 종합 → LangGraph → Dashboard다. 이번 단계는 교차검증 완료나 최종 뉴스 생성을 포함하지 않는다.

Track A는 기존 프로젝트 입력의 제목과 허용된 RSS 설명을 재사용한다. 제목은 사용자가 명시적으로 제공·재사용을 요청한 프로젝트 메타데이터의 로컬 처리 범위에서 분석한다. 이는 출판사가 포괄적 라이선스를 부여했다는 뜻이 아니다. 새 HTML 텍스트는 별도 권한 확인 없이 처리·저장·외부 전송하지 않는다. 주요 사건 6개 기사에 대한 추가 접근은 robots 및 HTTP HEAD 접근성만 확인하고, 부제목·리드·소제목을 추정하지 않는다. 허가된 상황용 HTML/OG/JSON-LD 및 명시적 본문 selector 추출기는 별도로 테스트했다.

A1은 제목만, A2는 실제로 다른 허용된 보조 텍스트까지, A3는 허용된 전체 기사까지다. 같은 문장이 여러 필드에 반복돼도 증거를 늘리지 않는다. RSS 설명, OG description, 진짜 부제목, 내부 소제목, 리드와 검색 서비스 요약을 구분한다. 검색 서비스 요약은 원문으로 취급하지 않는다. 이번 6개 주요 기사의 외부 전송 허가는 unknown이므로 gpt-5.4-mini는 호출하지 않고 Pydantic 구조의 로컬 규칙 분석을 실행한다. OpenAI Structured Outputs 경로는 비용·텍스트 전송 권한 확인 전에는 호출되지 않는다.

각 관찰은 원문 일부, evidence_id, 규칙 해석을 연결한다. `to send`는 예정 표현, headline simple present는 실제 완료 여부 미확인, `met`는 과거형 보도다. 이 문법 관찰은 사건이 실제 발생했다는 검증이 아니다. Security/Military 같은 태그도 매체가 편향됐다는 판정이 아니다. 문자열 근거 일치율은 위치 확인률이며 의미적 지지·분석 정확도와 구분한다.

Track B는 사건 대표 제목·행위자·행동·장소·날짜에서 동적 쿼리를 생성한다. 군사·외교 사건은 당사국 공식 자료와 통신사를 우선하고, 인도주의 보고서는 사건 적합성을 별도 확인한다. 공식 발표는 주체의 주장으로, 통신사 원천은 origin_group으로 관리한다. 메타데이터만 있거나 권한·사건 관련성이 미확인인 자료에서 사실 후보를 만들지 않는다. 내용이 허용·확인되면 실제 문장에 연결한 후보/주장만 추출하고 최종 사실 검증으로 표현하지 않는다.

[ReliefWeb 공식 문서](https://apidoc.reliefweb.int/)는 승인된 appname을 요구한다. 현재 설정에 승인 appname이 없어 데이터 API는 비활성화한다. 공개 API 사용 가능성과 보고서 원저작권을 구분한다. 최대 1,000건/호출·10,000회/일이라는 [공식 제한](https://apidoc.reliefweb.int/read/response/)보다 이번 상한 10회가 우선한다. `date.original`과 ReliefWeb 등록 날짜 `date.created`를 구분하고, `source`·`origin`과 본문 필드를 확인한다. API 키는 publish 인증과 혼동하지 않는다. 원문 재이용 조건은 보고서마다 필요하다.

## Readiness 기준

| 상태 | 기준 |
|---|---|
| headline_analysis_ready | 해당 사건에서 로컬 허용 제목의 범위 제한 분석이 최소 1건 완료 |
| supplementary_framing_ready | 서로 다른 2개 이상 매체에 허용된 A2/A3 보조 근거와 분석 존재 |
| full_article_analysis_ready | 서로 다른 2개 이상 매체에 허용된 A3 전체 기사 존재 |
| multi_source_framing_ready | 서로 다른 2개 이상 매체의 A1 이상 범위 제한 분석 완료. 독립 사실 검증은 아님 |
| factual_evidence_ready | 실제 내용·사건 관련성·처리 권한이 확인된 Track B 자료 최소 1개 |
| cross_verification_ready | 사용 가능한 내용 근거에서 확인된 독립 원천 최소 2개. 검증 완료 상태는 아님 |
| neutral_brief_ready | 위 교차검증 준비 조건과 추적 가능한 사실/주장 후보 존재 |
| detailed_neutral_summary_ready | 이번 단계에서는 false. 충분한 상세 내용·후속 검증·생성 평가가 아직 없음 |

OpenAI 분석 8회, Web Search 3회, Tavily Search 5회, Extract 2회, ReliefWeb 10회가 영속 실행 원장의 상한이다. 실패·중단 요청도 예약 후 재시도하지 않는다. 비용·무료 잔여량·권한 gate를 먼저 확인한다. 원본 V2는 보존하고 `dual_track/` 하위 및 별도 로그/평가 폴더에 기록한다. API 키·unknown 권한 원문·대형 체크포인트를 저장하지 않는다.
