# Phase 12.1 — News Functionality Recovery

검토일은 2026년 11월 30일(KST)이다. 워드마크, 기존 스타일과 여섯 페이지를 유지했다.

## 표시 차단 원인과 변경

기존 FRONT PAGE는 Phase 09의 `app_ready_news.json`에서 명시적 표시 허가와 Level 1 이상을 모두 충족한 항목만 읽었다. 이 목록은 비어 있었다. 연구 인덱스는 Phase 07의 선택 사건에서 ID, 날짜, 개수만 내보냈다. FIELD LAB은 Live 노드 기록을 표시했지만 발견 후보를 뉴스 화면에 전달하지 않았다. 공급자 자료를 담은 저장 브리핑의 기존 허가 판정은 유지했다.

| 항목 | 표시 정책 |
| --- | --- |
| 기사 원문, 발췌, 공급자 제목 | 기존 허가 확인이 필요한 공급자 경로에 둔다. 새 편집 피드는 이 필드를 입력으로 받지 않는다. |
| 직접 확인한 원문 링크와 출처 이름, 소재국, 발행일 | 해당 필드를 각각 검토한 경우만 직접 참조로 표시한다. URL은 HTTPS를 요구하고 약관 링크를 기록한다. |
| 자체 작성 제목, 개요, 귀속 브리핑 | 기능적으로 구분된 편집 레코드에서 필드 승인과 근거 연결을 확인한다. Level 0 발견 카드도 열 수 있다. Level 1의 브리핑 귀속 원천은 하나여야 한다. |
| 강조점, 프레이밍, 검증, 원천 독립성 | 실제 보도에서 확인한 강조점과 범위, 원천 귀속을 표시한다. 프레이밍 유형과 독립 교차검증은 충분한 근거가 있을 때 표시한다. |

NewsAPI.ai 무료 체험 결과의 역할은 공급자 검색 범위와 파이프라인 평가다. UI에는 Live 실행의 날짜와 개수 등 운영 집계를 표시한다. 기사 표시·보존·전송은 공급자의 계약과 별개로 발행자의 조건도 적용된다. Al Jazeera는 완전한 외부 페이지로 직접 링크하며 프레임에 삽입하지 않는다. Axios는 공개 기사 링크와 편집자가 작성한 취재 범위 설명을 표시한다. OCHA와 UNIFIL은 발표 내용을 한국어로 요약하고 출처에 귀속했다. EU 브리핑은 의회나 공동선언 문서의 직접 인용 대신 유럽이사회가 작성한 회의 결과의 사실 카드를 사용하고 저작권 표기와 요약임을 표시했다.

[NewsAPI.ai 체험 범위](https://help.newsapi.ai/how-does-the-free-trial-work/) · [데이터 이용 범위](https://help.newsapi.ai/what-am-i-allowed-to-do-with-the-data-from-newsapi-ai/) · [Al Jazeera 이용 조건](https://terms.aljazeera.net/) · [Axios 이용 조건](https://legal.axios.com/terms-of-use) · [유엔 이용 조건](https://www.un.org/en/about-us/terms-of-use/) · [유럽이사회 재이용 조건](https://www.consilium.europa.eu/en/about-site/copyright/)

## 실제 화면에 표시한 사건

| 날짜 | 자체 작성 사건 제목 | 브리핑 | 출처 |
| --- | --- | --- | --- |
| 11월 29일 | 네타냐후·아이젠코트, 이스라엘 통합정부 구성 논의 | Level 0 개요 | [Al Jazeera](https://www.aljazeera.com/news/2026/11/29/eisenkot-netanyahu-hold-talks-can-they-agree-on-a-unity-government), [Axios](https://www.axios.com/2026/11/30/trump-netanyahu-iran-strikes-new-government) |
| 11월 26일 | 가자 피란민 시설 침수 위험에 배수·쉼터 보강 | Level 1 귀속 브리핑 | [OCHA](https://www.ochaopt.org/content/humanitarian-situation-report-26-november-2026), [Al Jazeera](https://www.aljazeera.com/news/2026/11/25/winter-rains-threaten-1000-gaza-shelter-sites-councils-warn) |
| 11월 20일 | 유엔 평화유지군, 남부 레바논 주민의 안전 우려 보고 | Level 1 귀속 브리핑 | [UNIFIL](https://unifil.unmissions.org/en/node/137577) |
| 11월 20일 | EU·영국 정상회의서 가자지구 구호·재건 공조 논의 | Level 1 구조화 계획 기반 귀속 브리핑 | [유럽이사회](https://www.consilium.europa.eu/en/meetings/international-summit/2026/11/20/) |

통합정부 협상에서 Al Jazeera는 양측 협상 전망과 아이젠코트의 정치적 선택을 살폈다. Axios는 트럼프와의 인터뷰를 중심으로 이란 관련 발언과 차기 정부 구성의 맥락을 다뤘다. 두 매체가 회동 자체를 어떤 독립 원천에서 확인했는지는 검증되지 않았다. 가자 침수 대응에서 OCHA는 실제 지원과 배수 정비를 집계했고 Al Jazeera는 지방자치단체의 침수 경고와 장비 부족을 보도했다. Al Jazeera 보도로 OCHA의 지원 수치를 교차 확인할 수 없다.

## Live 실행과 비용

- 11월 30일 23:12 KST LangGraph Live 1회에서 RSS 6개 출처를 점검했다. 정제된 메타데이터 49건에서 다매체 후보 3건을 찾았다. 선별 사건의 추가 검토에서 검증 레코드 26건이 남았으나 합성 단계에 승인된 근거 카드가 0개여서 Level 0으로 종료했다. 노드 실행 합계는 22.64초다. 새 세션 Live 결과도 동일한 운영 필드를 FRONT PAGE에 전달한다. 뉴스 카드 네 건은 링크와 내용을 별도로 검토해 등록했다. Live 후보는 화면의 탐지 목록에 반영되며 출처 사용 조건과 사건 동일성 확인을 거쳐야 편집 뉴스로 승격할 수 있다.
- NewsAPI.ai 6회에 사용량 확인 요청이 포함된다. 계정 할당량 사용 집계가 19에서 23으로 늘었다. 공급자 금액 청구는 확인되지 않았다. GNews와 Tavily는 각각 0회다.
- OpenAI 4회, 입력 1,355 및 출력 124토큰. 표준 단가 기준 추정 USD 0.00157425다. 첫 2회에서 구조화 결과 검증에 실패해 표시에서 제외했다. 허용 ID를 스키마에서 제한한 두 번째 실행은 3.376초에 완료됐다. 실제로 도구를 호출해 승인된 두 사실 카드를 찾아 구조화 계획을 만들었으며, 제목과 본문 2개 문장의 인용 연결 규칙을 통과했다. 모델은 사실 카드의 선택과 배열을 담당하고 문장은 검토된 템플릿을 렌더링했다. RSS, NewsAPI.ai의 기사 콘텐츠 및 제3자 원문은 외부 전송 입력에 포함하지 않았다. [gpt-5.4-mini 단가](https://developers.openai.com/api/docs/models/gpt-5.4-mini)
- 페이지 렌더링은 읽기만 수행한다. FIELD LAB의 명시적 버튼 실행과 별도 CLI가 외부 API 진입점이며 SDK 자동 재시도는 설정에서 비활성화했다.

## 검증과 남은 범위

Chrome에서 뉴스 목록, 사건 상세 이동, Level 0 안내, 귀속 브리핑, 매체 비교, 근거 페이지, 외부 기사 링크, Live 탐지 결과 및 저장 연구 구분을 확인했다. 실제 보도 네 건 중 세 건의 귀속 브리핑을 제공한다. 현재 근거로는 Level 2와 3을 제공할 조건이 충족되지 않는다. 편집 목록은 검토된 스냅샷으로 관리하며 자동 군집의 제목·원문을 검토 없이 공개하지 않는다.
