# NewsAPI.ai·GNews 실제 뉴스 콘텐츠 확보 실험

실행일: 2026-11-30 (Asia/Seoul). 범위: **비공개 API 기능·커버리지·품질 평가**. 기존 참고 자료, Notebook 04/05 및 Phase 06 결과를 보존했다.

## 1. 결론

**내용 수신 0건이라는 기술적 병목은 해소됐다.** NewsAPI.ai의 기사 본문형 텍스트와 GNews의 짧은 콘텐츠를 실제 API에서 받았다. 다만 **원문 저장·외부 LLM 전송·실제 연구 이용까지 승인된 데이터셋 확보와는 구분**해야 한다.

- NewsAPI.ai 100개, GNews 20개 고유 URL 메타데이터 유지: 합계 120개. 원문 텍스트는 RAM에서 지표를 계산한 뒤 폐기했다.
- 7일 범위·제목 기반 중동 분쟁 관련 후보: NewsAPI.ai 38개, GNews 16개. 일반 뉴스 후보만 군집에 사용하면 각각 35개·16개다. **120개 모두를 중동 분쟁 관련 기사로 보고하지 않는다.**
- 관련성·기사 유형·로컬 내용 규칙을 함께 통과한 비공개 평가용 후보는 **34개 + 10개 = 44개**다. 이는 일반 연구 분석 권한 또는 수동 의미 검증 완료 수가 아니다.
- 통합정부 논의 사건 후보: 통합 12개 매체·6개 확인 국가, 그중 API 콘텐츠 10개 매체·5개 국가. 독립 원출처 및 개별 진술 지지는 미확인이다.
- 완전성이 검증된 Full Article 0개, 외부 LLM 분석 준비 기사 0개, 교차검증·중립 요약 준비 사건 0개다.
- 기술적 실험은 유의미한 진전이다. **연구 분석 이용 근거까지 포함한 최소 데이터 확보 성공 기준은 아직 충족하지 못했다.**

## 2. 환경·키·계정 확인

기존 Python 3.11.11 `.venv`와 등록된 `project-llm-py311` 커널을 사용했다. 실험에 필요한 `NEWSAPI_AI_KEY`와 `GNEWS_API_KEY`는 Git에서 제외되는 프로젝트의 로컬 `.env`에서 읽었다. 키 값은 출력·로그·Notebook에 포함하지 않았다.

| 항목 | NewsAPI.ai | GNews |
|---|---|---|
| 인증 | 사용량 및 기사 검색 HTTP 200 | 기사 검색 HTTP 200 |
| 계정 플랜명 | API 응답으로 확인 불가 | 명시 플랜명 확인 불가, 응답 information에 Free 제한 안내 |
| 무료 평가 여부 | 2,000 토큰·사용0은 무료 제공량과 일치, 플랜명 확정 아님 | 12시간 지연 Free 제한 메시지 및 짧은 콘텐츠 관측 |
| 교육 승인 | 미확인 | 미확인, 교육/Essential 활성화로 가정하지 않음 |
| 사용 가능 엔드포인트 | usage, article/getArticles, event/getEvents 실제 성공 | v4/search 실제 성공; 별도 미문서 계정 API 추측 안 함 |
| 반환 수 | 최초 100개/검색 | 성공 요청당 10개 |
| 본문 | body에 긴 기사 텍스트 수신 | content 약250자와 잘림 부가 표시 |
| 최신성 | 현재 7일 범위 요청, 실제 날짜 재검사 | 미확인 플랜을 고려해 종료시각을 실행 12시간 전으로 제한 |
| 잔량 | 총 할당2,000, 최종 사용10 → 추정 잔량1,990 | 실제 일일 잔량·월간 사용량 미확인 |

NewsAPI.ai의 `availableTokens=2000`은 마지막 `usedTokens=10`과 함께 해석했다. 이를 잔량2,000으로 오인하지 않았다. GNews 일일 100회는 문서상 무료 한도이며 현재 계정의 남은 호출 수로 기록하지 않았다.

인증 근거: [NewsAPI.ai usage](https://newsapi.ai/documentation?tab=usage), [NewsAPI.ai 검색](https://newsapi.ai/documentation?tab=searchArticles), [GNews 인증](https://docs.gnews.io/authentication), [GNews 검색](https://docs.gnews.io/endpoints/search-endpoint).

## 3. 실제 응답 필드

| 구분 | NewsAPI.ai | GNews |
|---|---|---|
| 최상위 | articles.results, events.results, 사용량 필드 | information, totalArticles, articles |
| 기사 | title, body, url, 날짜, source, lang, URI, 중복/이벤트 관련 선택 필드 | title, description, content, url, publishedAt, lang, source |
| 출처 국가 | source.location의 국가 객체, 없으면 null | source.country; 언론사 소재국 |
| 부제목 | 별도 반환 확인0 | 별도 반환 확인0 |
| 설명 | 별도 description 확인0 | 20개 |
| 콘텐츠 | 본문형 텍스트100개 | 짧은 텍스트20개 |
| 통신사·독립성 | 일괄 확정 필드 없음, authors 존재 여부와 출처 구분 | source는 통신사 원천을 보장하지 않음 |
| 이벤트 | native event 검색10건과 기사 event URI 정보 기록 | native 사건 군집 API 사용 안 함 |

본문 길이·필드명은 실시간 결과로 확인했다. 과거 타당성 문서의 기능 설명을 실제 계정 entitlement로 대체하지 않았다. API 원문 응답·기사 body/content·description은 체크포인트나 Notebook 출력으로 남기지 않았다.

## 4. 수집 및 품질 수치

| provider | collected_articles | sources | countries | relevant_in_window_articles | relevant_country_count | descriptions | content_received | word_mean | word_median | quality_screen_passed | local_evaluation_ready | external_LLM_ready |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| newsapi_ai | 100 | 80 | 20 | 38 | 12 | 0 | 100 | 720.03 | 518.5 | 99 | 34 | 0 |
| gnews | 20 | 17 | 7 | 16 | 7 | 20 | 20 | 43.3 | 43.0 | 11 | 10 | 0 |


`word_mean/median`은 저장된 전체 후보별 실제 content/body의 단어 수다. GNews description 단어 수는 별도 필드이며 content와 합쳐 부풀리지 않았다. sources/countries는 전체 후보 범위, relevant_country_count는 제목 관련 후보 범위다. Unknown 국가를 국가 다양성 수에 넣지 않았다. 세부 국가·언론사별 수는 `country_coverage.csv`, `source_coverage.csv`의 전체 count와 relevant_count를 함께 본다.

### Level 분포

| provider | level_0 | level_1 | level_2 | level_3 | level_4 |
| --- | --- | --- | --- | --- | --- |
| newsapi_ai | 0 | 1 | 99 | 0 | 0 |
| gnews | 0 | 9 | 11 | 0 | 0 |


Level 2는 **실질 텍스트가 있지만 전체 범위를 확정하지 못한 경우도 포함하는 보수적 분류**다. 이번에는 완전성을 독립 확인하지 못해 긴 NewsAPI.ai 텍스트도 Level 4로 올리지 않았다. Level 3는 상당한 텍스트에 잘림/누락 신호가 함께 확인된 경우만 허용했다. 이 분포가 NewsAPI.ai의 긴 텍스트와 GNews의 짧은 발췌가 동등한 분석 범위를 가진다는 뜻은 아니다.

품질 검사는 문자·단어·문장, 제목 용어 겹침, 행위자/행동, 인용/귀속 신호, 맥락 연결, 메뉴·광고 신호, 중복 문장, 잘림 표시를 로컬에서 계산했다. **규칙 통과는 문장 의미·인용 정확성·사실의 참을 입증하지 않는다.** 긴 유럽 선거 기사도 본문에 Israel 등이 있어 최초 검색에 섞였다. 따라서 내용 규칙 통과99개와 사건 관련 후보38개를 분리했다.

API별 최소5개 표본의 로컬 진단 결과를 Notebook에 표시했다. GNews 초기 사전 요청10개는 원문을 즉시 폐기했으므로 저장된 길이·용어 겹침 지표만 제한적으로 재검토했다. 추가 페이지5개 이상에는 전체 로컬 진단을 적용했다. 첫 요청의 잘림 검사 누락을 완전한 본문이라는 근거로 사용하지 않았다. **수동 원문 정독/의미적 지지 검증은 하지 않았으며 이를 완료했다고 주장하지 않는다.** 원문을 외부 LLM으로 보내 품질을 평가하지 않았다.

원문 URL은 API별 최대5개 HEAD 표본으로 확인했다. 결과는 `url_verification.json`: HTTP200 6개,403 3개,406 1개. 200은 기사 내용·발행일·soft-404 검증이 아니고,403/406도 기사 부재가 아니다. 접근 제한을 우회하지 않았다. 나머지는 API에 URL이 존재한다는 수준으로 기록했다.

## 5. 수집 결정과 오류

- 최초 NewsAPI.ai 검색100개와 GNews 첫10개를 A/B 공용으로 재사용했다. GNews는 첫 결과에 관련 후보가 있어 다음 페이지10개를 수집했다.
- GNews 3번째 검색에서429가 발생했다. 최초 구현이 페이지 사이의 1초 간격을 보장하지 않은 것이 원인이며 즉시 중단했다. **실패 요청을 재시도하지 않았다.** 이후 클라이언트에 응답 완료 후 최소1.1초 간격을 추가했지만 이번 실험에서는 GNews를 다시 호출하지 않았다.
- 최초 NewsAPI.ai 검색은 본문 키워드 매칭 때문에 비관련·간접 보도도 섞였다. 관련성 미확인 후보는 별도 보존하고 일반 뉴스 군집 입력에서 제외했다.
- 사건 대표 제목으로 확장한 뒤, 잔여 예산에서 자동 추출한 당사국 Pakistan/Israel의 기사도 추가 탐색했다. 파키스탄 동맹 회의 보도와 이스라엘 칼럼·분석은 해당 주제일 뿐 기존 사건과 같다고 강제 편입하지 않았다.
- NewsAPI.ai 기사 검색5회 원시 반환 합계123개, GNews 성공2회 합계20개다. 중복 및 최대100개 유지 정책을 적용해 최종100/20개를 남겼다. 기존 프로젝트 결과를 삭제한 것이 아니라 이번 실험 후보의 유지 한도를 적용했다.
- 기사 유형의 URL/제목 신호로 NewsAPI.ai opinion/analysis 5개를 구분했다. 그중 관련 후보3개를 일반 뉴스 군집 입력에서 제외했다. 유료벽을 뜻하는 URL도 본문 접근 허가로 해석하지 않았다.

## 6. 군집 비교와 사건별 확보

기존 MiniLM을 로컬에서 사용하고 V2 `identity_check`, complete linkage, 0.70,72시간을 유지했다. `.8 semantic + .2 TF-IDF`를 사용했다. 비교 입력은 권한 범위를 맞추기 위해 제목으로 통일했으며 기존 RSS description까지 사용하던 V2와 정확히 같은 임베딩 입력은 아니다. 이번 RSS 기준도 같은 제목-only 설정으로 재계산했다. 임계값을 낮춰 군집 수를 늘리지 않았다.

기존 RSS97개 중 검증 날짜가 있는91개를 사용했다. 새 API 관련 일반 뉴스35+16개를 더해 통합142개다. API 날짜는 제공자 발행시각을 파싱한 것이며 출판사 독립 확인 날짜로 승격하지 않았다.

| dataset | input_article_count | source_count | publisher_country_count | multi_article_candidates | two_plus_country_candidates | three_plus_country_candidates |
| --- | --- | --- | --- | --- | --- | --- |
| newsapi_ai | 35 | 33 | 12 | 2 | 1 | 1 |
| gnews | 16 | 14 | 7 | 0 | 0 | 0 |
| combined | 142 | 55 | 18 | 2 | 2 | 2 |
| existing_RSS_only | 91 | 8 | 7 | 2 | 2 | 1 |


후보 수는 사람의 정답 라벨·검증된 사건 수가 아니다. 다국가 후보는 통합2개로 기존과 같고, 3국 이상 후보가1→2개로 바뀌었다. 기사 수 증가 자체를 군집 정확도 향상으로 해석하지 않는다.

### 사건별 콘텐츠

| representative_title | article_count | source_count | country_count | substantive_evaluation_content_articles | content_publisher_count | content_country_count | full_article_count |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Pakistan sends troops to Saudi Arabia amid Houthi attacks | 5 | 5 | 5 | 1 | 1 | 1 | 0 |
| Israel's Netanyahu and Eisenkot meet to discuss forming unity government | 12 | 12 | 6 | 10 | 10 | 5 | 0 |


파키스탄 병력 파견 사건의 다국가 RSS 제목은 늘었지만 해당 **같은 군집**에 연결된 실질 API 텍스트는1개국1건에 그쳤다. 다른 파키스탄 동맹 회의 기사들을 억지로 추가하지 않았다. 통합정부 논의는 API 단독에서도10개 매체·5개국 내용 후보를 확보했다.

아래는 통합정부 후보에 들어간 실제 기사 메타데이터다. 본문 인용문은 저장하지 않았다.

| country | source | title | published_at | content_words | url |
| --- | --- | --- | --- | --- | --- |
| United States | Union-Bulletin | Israel's Netanyahu and Eisenkot meet to discuss forming unity government | 2026-11-29T12:16:54+00:00 | 506 | https://www.union-bulletin.com/news/world/israels-netanyahu-and-eisenkot-meet-to-discuss-forming-unity-government/article_a506b5da-8506-5b9b-bb59-92dbad034974.html |
| Unknown | The Washington Sun | Israel's Netanyahu and Eisenkot Meet to Discuss Forming a Unity Government | 2026-11-29T12:44:11+00:00 | 493 | https://www.washingtonsun.com/foreign-policy/israel-netanyahu-eisenkot-discuss-forming-unity-government |
| United Kingdom | The Argus | Israel's Netanyahu and Eisenkot meet to discuss forming unity government | 2026-11-29T12:41:40+00:00 | 451 | https://www.theargus.co.uk/news/national/26772316.israels-netanyahu-eisenkot-meet-discuss-forming-unity-government/ |
| United States | KSAT | Israel's Netanyahu and Eisenkot meet to discuss forming unity government | 2026-11-29T10:32:00+00:00 | 487 | https://www.ksat.com/news/2026/11/29/israels-netanyahu-and-eisenkot-meet-to-discuss-forming-unity-government/ |
| South Korea | The Korea Times | Israel's Netanyahu, Eisenkot meet to discuss forming unity government | 2026-11-29T12:23:02+00:00 | 325 | https://www.koreatimes.co.kr/world/20261129/israels-netanyahu-eisenkot-meet-to-discuss-forming-unity-government |
| United States | AccessWDUN | Israel's Netanyahu and Eisenkot meet to discuss forming unity government | 2026-11-29T12:26:56+00:00 | 586 | https://accessnorthga.com/ap_article/israels-netanyahu-and-eisenkot-meet-to-discuss-forming-unity-government |
| United Kingdom | The Irish News | Israel's Netanyahu and Eisenkot meet to discuss forming unity government | 2026-11-29T10:44:19+00:00 | 294 | https://www.irishnews.com/news/world/israels-netanyahu-and-eisenkot-meet-to-discuss-forming-unity-government-N4ON726SRZJBTO2T7RQC2MAXWQ/ |
| New Zealand | Stuff | Israel's Netanyahu and Eisenkot meet to discuss forming unity government | 2026-11-29T10:50:54+00:00 | 205 | https://www.stuff.co.nz/world-news/361065189/israels-netanyahu-and-eisenkot-meet-discuss-forming-unity |
| United States | Eagle-Tribune | Israel's Netanyahu and Eisenkot meet to discuss forming unity government | 2026-11-29T10:32:00+00:00 | 307 | https://www.eagletribune.com/region/israels-netanyahu-and-eisenkot-meet-to-discuss-forming-unity-government/article_332eb3e6-489a-5813-a99f-134eabaa831a.html |
| Canada | thespec.com | Israel's Netanyahu and Eisenkot meet to discuss forming unity government | 2026-11-29T10:32:56+00:00 | 84 | https://www.thespec.com/news/world/middle-east/israel-s-netanyahu-and-eisenkot-meet-to-discuss-forming-unity-government/article_eba5c51d-6e79-588f-adad-d592c240e5a0.html |
| France | France 24 | Israel's Netanyahu and Eisenkot meet to discuss forming unity government | 2026-11-29T12:27:26+00:00 | RSS only | https://www.france24.com/en/israel-s-netanyahu-and-eisenkot-meet-to-discuss-forming-unity-government |
| United States | NPR | Israel's Netanyahu and Eisenkot met to discuss forming 'national unity government' | 2026-11-29T11:46:08+00:00 | RSS only | https://www.npr.org/2026/11/29/nx-s1-6057115/israels-netanyahu-and-eisenkot-meet-to-discuss-forming-unity-government |


제목이 동일·유사한 복수 기사와 `ap_article` 경로 같은 재배포 신호가 있다. **매체10개를 독립 보도10개라고 계산하지 않았다.** 통신사 원천·원취재 여부는 null/unknown으로 남겼다. 기사 내부 중복 문장 검사와 통신사 기사 간 재배포 검사는 다른 문제다. 이번에는 원문 해시나 텍스트를 영구 보관해 통신사 원문을 역구성하지 않았다.

NewsAPI.ai native 사건 검색은 실제 성공했고10개 이벤트 메타데이터를 받았다. 로컬 두 사건과 검색 조건·표본 범위가 다르므로 10대2를 성능 우위로 비교하지 않았다. `expansion_audit.json`에 실제 이벤트 URI·제목·기간과 당사국 검색 조건을 기록했다. 자동 군집·URI 존재만으로 개별 진술을 지지한다고 판정하지 않았다.

## 7. 이용 조건·준비 상태

접근, 로컬 처리, 일시 처리, 원문 보관, 외부 전송, 파생 지표 보관, 표시를 별도 필드로 기록했다. 처리·저장 조건을 묶던 기존 함수는 수정하지 않고 이번 전용 경로에서 분리했다. 기존 스키마에는 본문을 넣지 않고 범위가 제한된 메타데이터만 전달했다.

| 행위 | 이번 상태 | 적용 범위 |
|---|---|---|
| access_status | allowed | 실제 인증 검색 성공 |
| local_processing_permission | conditional | 비공개 API 기능·품질 평가 |
| temporary_processing_permission | conditional | 본문 RAM 처리, 즉시 폐기 |
| raw_storage_permission | unknown | 플랜/원출처 권리 불확실 → 원문 보관0 |
| external_api_permission | unknown | LLM 전송0, 불명확 상태를 허가로 바꾸지 않음 |
| derived_output_storage_permission | conditional | 공급자 평가용 지표·로그, 실제 연구/공개 서비스와 분리 |
| display_permission | unknown | 공개 앱 표시·원문 재배포 안 함 |

NewsAPI.ai 무료는 서비스 평가용이며 실제 연구·공개 프로젝트에는 유료가 필요하다. 유료 플랜의 저장·비학습 외부 AI 처리 안내는 공급자 측 조건이며 출판사 저작권을 일괄 부여하지 않는다. 이번에는 플랜명·유료 권한이 미확인이라 이를 자동 적용하지 않았다. [NewsAPI.ai 약관](https://newsapi.ai/terms)

GNews는 비상업 개인·학술·평가 이용 및 합리적 캐시 조건을 제공하나, 교육 승인은 키만으로 확인되지 않는다. 외부 LLM·장기 코퍼스·공개 뉴스 앱 및 출판사 권리를 미확인으로 분리했다. [GNews 약관](https://gnews.io/legal/terms-of-service), [교육 프로그램](https://gnews.io/student-education)

local_analysis_ready는 **비공개 기능 평가에서 텍스트를 점검할 수 있는 후보**의 의미다. 일반 연구 허가가 아니며 `local_analysis_scope`에 그 범위를 명시했다. 연구 단계의 원문·외부 LLM 준비 기사 수는0이다. 기사별 content_received/quality_passed/local_ready/external_ready/raw_ready를 별도 저장했다.

사건별 multi_source_headline_ready, multi_source_content_ready, multi_country_content_ready는 확보 범위를 나타낸다. 실제 프레이밍 분석·사실 근거·교차검증·중립 요약은 모두 false다. 독립 원천·개별 진술 지지·권한 검토 없이 이를 true로 올리지 않았다.

## 8. 호출량·과금·실행 시간

| 항목 | 결과 |
|---|---|
| NewsAPI.ai | 총9회: 사용량3회 + 기사 검색5회 + native 사건 검색1회 |
| NewsAPI.ai 실제 토큰 | 최종 usedTokens10, 최초0 → 10소비; 기사5 + 사건5와 일치 |
| NewsAPI.ai 잔량 추정 | 2,000할당 -10사용 =1,990 |
| GNews | 총3회: 검색 성공2회,429 실패1회; 실패 요청의 실제 한도 차감은 미확인 |
| OpenAI / Tavily | 0 / 0 |
| 재시도 / 결제 / 충전 | 0 / 0 / 0 |

| 실제 API HTTP 시간 합계 | 37.967초, 캐시 재생 제외 |
| 최초 Notebook 실행 | 42.208초 |
| 최종 캐시 기반 Notebook 재생 | 12.635초; 추가 API 호출 없음 |


처음42.208초 이후 당사국 검색을 추가한 실행은17.24초, 최종 재생은12.635초였다. API 시간 합계는 여러 실행에 분산된 실제 HTTP 시간을 합친 것이어서 어느 한 Notebook 실행 시간과 같지 않다. 조사·개발 전체 벽시계 시간은 계측하지 않았다.

달러/유로 청구액은 API에 반환되지 않아 금액0으로 단정하지 않았다. 확인된 할당 안에서 수행했고 결제·업그레이드·자동 초과 과금 설정을 변경하지 않았다. NewsAPI.ai의 API 토큰은 OpenAI 모델 토큰이 아니다. 비용·실제 차감·계정 미확인 항목은 `news_api_usage_cost_2026-11-30.json`을 참조한다.

## 9. 최종 API 선택 및 Phase 07 판단

**다음 검증의 Primary는 NewsAPI.ai**다. 실제 본문형 텍스트, 출처 국가, 이벤트 검색을 확인했고 GNews보다 훨씬 많은 텍스트를 제공했다. 다만 일반 연구를 계속하려면 유료 연구 이용 범위 또는 별도 계약을 먼저 확정해야 한다. 무료 평가를 실제 연구·서비스로 전용하지 않는다.

GNews는 현재 관측한 짧은 발췌와 지연 조건에서는 보조 검색·메타데이터 공급자다. 교육 승인 또는 Essential 권한을 사용자가 확인한 뒤에야 본문 재시험이 가능하다. 429 이후 재호출은 다음 사용자 지시 없이는 하지 않았다.

구조는 **공식 RSS → 기존 Event Discovery → NewsAPI.ai 사건별 내용 확보 → 권한·원천·주장 근거 검사 → 분석**을 권장한다. GNews는 필요할 때만 보조한다. 코드·인터페이스 수준의 다음 단계 설계는 가능하지만 **실제 외부 LLM 분석·교차검증 Phase 07 실행은 아직 준비되지 않았다.**

남은 작업: 플랜·연구 권리 확인, 출판사별 외부 전송·보관 범위, 독립 원출처·통신사 확인, 최소2개국 내용의 개별 진술 지지 검토, 기사 완전성 및 수동 의미 품질 검증. 이번 단계에서는 LLM 기사 분석·뉴스 생성·통합 UI를 구현하지 않았다.

## 10. 파일·Cell 실행·보존·검증

Notebook `notebooks/06_news_api_live_experiment.ipynb`의 **12개 코드 Cell을 순서대로 실행하고 출력 저장**했다. 인증·수집·오류·내용 지표·권한·군집·확장·준비 상태·비용까지 포함한다. 캐시 재생 시 완료/실패한 요청을 다시 보내지 않았다. 초기 계정·응답 확인은 Notebook 작성 전에 수행한 실요청을 재사용했다.

생성 모듈4개: `src/tools/newsapi_ai_client.py`, `gnews_client.py`, `news_api_collection.py`, `news_content_quality.py`. 기존 코드·정책 파일은 수정하지 않았다. 환경변수 파일의 뉴스 키2개 추가는 사용자 위치 안내에 따른 별도 승인 범위다.

결과:

- `data/raw/news_api_experiment/2026-11-30/`: 공급자 메타데이터2개, collection_errors.json. 원문 응답·기사 본문 없음.
- `data/processed/news_api_experiment/2026-11-30/`: normalized_articles.json, content_quality_summary.csv, article_permission_status.csv, discovered_events.json, event_content_coverage.csv, event_analysis_readiness.csv, expansion_audit.json, url_verification.json.
- `outputs/evaluation/news_api_experiment/2026-11-30/`: api_comparison.csv, source_coverage.csv, country_coverage.csv, content_level_distribution.csv, event_coverage_comparison.csv.
- `outputs/logs/news_api_live_experiment_2026-11-30.json`, `news_api_usage_cost_2026-11-30.json`.
- 본 문서 `docs/news_api_live_experiment.md`.

기존 오프라인 테스트146개 및 본문 경계 확인4개를 통과했다. 이는 데이터 확보량의 대체 성과가 아니다. 새 테스트 파일·시각화·대형 리팩터링·라이브러리 설치 없음. 기존 파일 해시·원본 키 파일·출력 비밀키 검사 결과는 실행 로그 verification에 기록했다. 기존 파일164개 및 Practice-llm 원본 `.env`의 내용이 보존됐다. Git commit/push 없음.
