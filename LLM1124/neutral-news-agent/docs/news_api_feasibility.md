# 뉴스 전문 API 타당성 조사 및 소규모 확인

확인일: **2026-11-30 (Asia/Seoul)**. 기존 구현·실험 결과를 보존하며, 뉴스 API 조사와 공개 접근 확인만 수행했다. 계정 생성, 결제, 충전, LLM 호출, Git commit/push는 하지 않았다.

## 1. 결론과 이번에 실제 확보한 것

**본문 제공 기능이 문서에 확인된 후보는 있으나, 이번에 새로 확보한 기사 콘텐츠는 0건이다.** 본문 확보 또는 동일 사건 다언론 분석 성공으로 보고할 수 없다. 전용 API 키가 `.env`와 프로세스 환경에 없었다. 키 값은 출력하지 않았다.

- 조건부 검증 우선순위: **NewsAPI.ai → GNews 교육 승인 → NewsData.io**. 최종 적격 판정을 받은 공급자는 아직 없다.
- NewsAPI.ai는 공급자 측 저장·LLM 처리 조건이 가장 명확하다. 무료분은 평가 전용이고 실제 대학 연구에도 유료가 필요하다.
- GNews는 교육 승인 시 무료 본문 접근이 가능하므로 비용 측면의 우선 대안이다. 외부 LLM·장기 코퍼스 이용 범위는 추가 확인한다.
- NewsData.io는 Basic 본문 제공을 공식 안내하지만, 이용 조건 및 문서 버전 차이를 해결한 뒤 검증한다.
- World News API는 본문 기능보다 **원문·파생 데이터 저장 제한**이 먼저 해결되어야 한다.
- NewsAPI.org, MediaStack, TheNewsAPI, GDELT는 현재 병목인 지속적인 본문 확보의 주 공급자로 부적합하다. 제한된 설명·발췌가 유용할 가능성까지 부정하는 것은 아니다.

이는 실제 내용 확보를 마친 도입 추천이 아니라 **사용자가 키를 발급해 검증할 후보 순위**다. 예산 상한과 원출처 권리도 미확정이다.

## 2. 기존 실패 원인 재검토

검토 근거: `notebooks/02_news_collection.ipynb`, `03_article_analysis.ipynb`, `03_article_analysis_v2.ipynb`, 기존 Tavily·Event Discovery·Phase 06 Notebook과 관련 모듈/저장 결과. 특히 다음 파일을 기준으로 실제 실패와 시도하지 않은 처리를 구분했다.

| 원인 | 저장 결과·코드 근거 | 판단 |
|---|---|---|
| 기술적 접근 실패 | 02 수집 로그의 Times of Israel HTTP 403, Arab News robots 상태 | 접근 실패이며 본문 내용 부족과 다르다 |
| 추출 품질 | Tavily 결과의 메뉴·관련기사·뉴스레터 혼입 | 텍스트가 길어도 기사 본문으로 인정할 수 없다 |
| 날짜·동일 기사 식별 | The Hill 발행일 검증, Hürriyet AMP/canonical 대응 문제 | 검색 성공과 기간 내 기사 확보는 다르다 |
| 사건 관련성 | Phase 06 사실 근거 검색 메타데이터 4건, 관련 내용 0건 | URL·제목 존재만으로 사건 지지 근거가 되지 않는다 |
| 일시 추출과 보존 혼동 | `outputs/logs/news_collection_gaza_ceasefire_202501.json`: 추출 성공 6/10, 영구 저장 허용 본문 0 | 기술적 확보 전체 실패라는 표현은 부정확하다 |
| 권한 미확인 | Phase 06의 `content_rights=unknown`, 외부 전송 미승인 | 명시적 법적 금지라고 단정할 수 없다 |
| 과도하게 결합된 정책 | `src/tools/framing_evidence_collector.py`의 `extract_head_fields`는 처리·저장 모두 allowed일 때만 실행; `extract_body_fields`도 동일 | 일시 처리와 영구 저장을 분리할 필요가 있다 |
| 시도 자체가 생략됨 | `src/tools/factual_evidence_collector.py`의 출처 점검은 HEAD, 본문 경로는 처리·저장 권한 게이트 | Phase 06 본문 0은 모든 출처의 기술적 추출 불가능을 입증하지 않는다 |
| 과거 URL 안전성 처리 | 정상 URL 내부 문자열을 비밀키로 오인한 기존 redaction 사례; Phase 06은 별도 안전 검사 도입 | 손상 URL 격리와 원문 보존 필요; 이번에 기존 파일을 수정하지 않았다 |

현재 기준값은 `outputs/evaluation/dual_track/metrics.json`: 제목 97, RSS 설명 35, 부제목·소제목·리드·본문 0, 사실 근거 0, 준비된 교차검증 사건 0이다. RSS 설명은 전체 프레이밍을 대표하지 않는다. 명시적 재배포 제한, 저장 제한, 외부 LLM 제한은 각각 따로 판정해야 한다.

## 3. API 데이터 제공 범위

상세 필드·기능·점수·공식 URL은 `api_comparison.csv`에 기록했다. 다음은 문서 기준이며 실시간 본문 품질 인증이 아니다. 부제목·소제목·리드·통신사 원천은 아래 공급자 모두에서 안정적인 공통 필드라고 확인하지 못했다. author나 source가 wire origin 및 편집 독립성을 보장하지 않는다.

| 서비스 | 본문·보조 텍스트 | 무료/가장 낮은 본문 접근 | 판단 |
|---|---|---|---|
| NewsAPI.ai | `body`, 길이 -1; 유료벽은 공개 부분, 추출 혼입 가능 | 일회 평가 토큰 / 실제 연구 $90/월부터 | 우선 검증 |
| GNews | 무료 content 250자, 유료·교육 승인 본문 | 교육 승인 무료 또는 €49.99/월 | 비용 대안 |
| NewsData.io | `content`, `meta_description`; AI summary는 원문 근거 아님 | 무료 본문 제외 / Basic $199.99/월 | 권한 확인 후 검증 |
| NewsAPI.org | description와 content 최대 200자 | 일반 유료에도 전체 본문 없음 | 주 공급자 제외 |
| MediaStack | description | 본문 필드 없음 | 발견용 보조 |
| World News API | text, summary, authors, 기사 그룹 | 무료 50포인트/일 또는 $39/월 | 저장 약관 장벽 |
| TheNewsAPI | description, snippet | 유료에도 짧은 snippet | 발견용 보조 |
| GDELT DOC | 제목·URL·출처국가·관측시각 | 무료, 본문 반환 없음 | 발견용 보조 |
| Guardian Open Platform | 요청 필드에 기사 텍스트 | 비상업 Developer 무료, 키 필요 | 한 매체 보조 후보 |

공식 본문 근거: [NewsAPI.ai 본문 설명](https://help.newsapi.ai/do-you-provide-the-full-article-text/), [GNews 응답](https://docs.gnews.io/json-response), [NewsData.io Basic 기능 안내](https://newsdata.io/blog/pricing-plan-in-newsdata-io/), [NewsAPI.org FAQ](https://newsapi.org/pricing), [MediaStack 문서](https://mediastack.com/documentation), [World News API 문서](https://worldnewsapi.com/docs/), [TheNewsAPI FAQ](https://www.thenewsapi.com/faq), [GDELT DOC 설명](https://blog.gdeltproject.org/gdelt-doc-2-0-api-debuts/), [Guardian 접근 수준](https://open-platform.theguardian.com/access/).

### 검색·출처·국가 해석

- NewsAPI.ai: `sourceUri`, `sourceLocationUri`는 매체·매체 소재지, `locationUri`는 기사 dateline 지역이다. 날짜·언어·페이지·이벤트 URI로 관련 기사를 탐색할 수 있다. 이벤트 연결 자체는 사건 동일성의 정답이 아니다. [공식 필터](https://newsapi.ai/documentation?tab=feedOfArticles)
- GNews: `country`는 언론사 국가이다. 기간·언어·페이지를 지원한다. 검토한 Search 표에는 강제 도메인 제한 파라미터가 없어 URL 후검증이 필요하다. [Search](https://docs.gnews.io/endpoints/search-endpoint)
- NewsData.io: 현재 **v2 `/api/2/news`**의 `source_url`, `next_page`, `published_at`을 사용해야 한다. v1의 `domainurl`, `nextPage`, `pubDate`와 혼용하면 안 된다. v2 country는 기사 귀속 국가로 설명되어 매체 본사/사건 국가와 같다고 확정하지 않았다. source 목록과 기사 원문을 대조해야 한다. [v2 문서](https://newsdata.io/documentation/news-api)
- NewsAPI.org Everything은 도메인·기간·언어·페이지를 지원하며 country 필터는 없다. [Everything](https://newsapi.org/docs/endpoints/everything)
- World News API는 출처 국가와 사건 위치 필터가 구분된다. MediaStack·TheNewsAPI의 국가/locale을 사건 발생국으로 해석하지 않는다.
- GDELT `sourcecountry`는 출처 국가이며 `seendate`는 관측시각이다. 확정 발행일이 아니다. 전체 텍스트를 검색한다는 말은 본문을 응답한다는 뜻이 아니다.
- Guardian edition은 독립적인 다른 국가의 언론사가 아니다.

중동·다국가 커버리지는 글로벌 색인에 대한 업체 설명만 확인했다. WAFA, The Hill, Hürriyet 등 개별 출처의 최신 본문 제공율과 통신사 재인용 비율은 **실측하지 못했다**. 따라서 언론사 수=독립 원천 수로 계산하지 않았다.

## 4. 무료·체험·가격 및 접근 조건

| 공급자 | 무료와 유료 구분 | 체험/카드/학술 |
|---|---|---|
| NewsAPI.ai | 일회 2,000 토큰, 최근 30일; 5K $90, 10K $150, 20K $220/월 | 무료 카드 불필요, 평가 전용; 실제 연구는 유료. 학술·회사 이메일 필요 |
| GNews | 무료 100회/일·12시간 지연; Essential 1,000회/일·25건/회 | 교육 심사 승인 시 Essential 기능 무료. 유료 10일 체험은 카드 필요 |
| NewsData.io | 무료 200크레딧/일·10건/회·12시간 지연; Basic 20K크레딧/월·50건/회 | 별도 학술 할인·카드 조건은 확인 필요, 자동 유료 체험 시작하지 않음 |
| NewsAPI.org | 무료 개발용 100회/일·24시간 지연; Business $449/월 | 내부라도 개발환경 밖 사용은 유료 필요 |
| MediaStack | 무료 100회/월; Standard $24.99/월·10K회 | 무료 HTTPS 가능, 유료 초과분 별도 과금 |
| World News API | 무료 50포인트/일; Reporter $39/월·500포인트/일 | 무료 카드 불필요; 유료 초과분 과금 주의 |
| TheNewsAPI | 무료 100회/일·3건/회; Basic $19/월·25건/회 | 무료 카드 불필요; 여전히 짧은 텍스트 |
| GDELT / Guardian | 무료 / 비상업 Developer 500회/일 | Guardian은 사용자 키 등록 필요; 상업·TDM·AI 계약 범위 확인 |

가격 근거: [NewsAPI.ai](https://newsapi.ai/plans), [GNews](https://gnews.io/pricing), [GNews 교육 신청](https://gnews.io/student-education), [NewsData.io](https://newsdata.io/pricing), [MediaStack](https://mediastack.com/pricing), [World News API](https://worldnewsapi.com/pricing/), [TheNewsAPI](https://www.thenewsapi.com/pricing).

**NewsData.io 공식 문서 불일치:** 가격표와 legacy Latest 안내는 무료 48시간, v2 News 문서는 무료 30일로 설명한다. 무료 계정의 실제 7일 검색 가능 여부는 미확정이다. Basic의 6개월 범위로는 이번 7일 테스트가 설계상 가능하지만 실제 키 권한을 확인해야 한다. v2를 기준으로 구현할 때 무료 48시간 또는 30일을 추정으로 고정하지 않는다.

## 5. 행위별 이용 조건과 정책 변경안

`content_permission_review.csv`는 9개 공급자 × 6개 행위를 분리한다. `conditional_*`은 조건부 공급자 계약 근거, `review_required`는 미확인, `prohibited_*`는 명시 제한이다. 어느 것도 원출처 저작권의 일괄 허가를 뜻하지 않는다.

1. **NewsAPI.ai 유료:** 자체 처리, 비학습 외부 AI 처리, 내부 보관, 파생 결과 소유를 명시한다. 앱의 제목·짧은 발췌·링크 표시는 공급자 측 허용 범위가 있으나 전체 원문 재게시·원시 피드 재판매는 다르다. 출판사 권리는 업체가 부여할 수 없다고 명시한다. [약관](https://newsapi.ai/terms)
2. **GNews:** 무료·교육은 비상업 연구 범위, 상업 사용은 유료다. 합리적 캐시는 허용하되 경쟁 데이터베이스·한도 회피용 대량 저장을 제한한다. 무기한 연구 아카이브·외부 LLM·서비스 요약 표시의 세부 범위는 저작권과 함께 확인한다. 미확인을 금지라고 바꾸지 않는다. [약관](https://gnews.io/legal/terms-of-service)
3. **NewsData.io:** 개인·내부 업무 API 사용 허가와 저작권 자료 복제 제한을 함께 검토해야 한다. 외부 LLM 전송·원문 저장·공개 뉴스 앱에 대한 권한은 서면 확인이 필요하다. MCP/AI 기능 광고는 재배포 라이선스가 아니다. [약관](https://newsdata.io/terms)
4. **World News API:** 3조는 정보 복사·저장뿐 아니라 파생·변형·해시 데이터 저장을 제한한다. 사전 서면 허가 캐시는 최대 1시간이다. 메모리 처리 후 요약만 저장하는 방식도 기본 허용이라고 볼 수 없다. 비교 사용은 별도 허용 문구가 있으므로 이번에는 기능·접근 상태 비교만 기록하고 기사 데이터는 저장하지 않았다. [약관](https://worldnewsapi.com/terms/)
5. **메타데이터 공급자:** NewsAPI.org의 개발환경 제한, APILayer/MediaStack 계약, TheNewsAPI의 사이트/API 약관 범위, GDELT 원출처 권리를 별도 확인한다. [NewsAPI.org](https://newsapi.org/terms), [MediaStack](https://mediastack.com/terms), [TheNewsAPI](https://www.thenewsapi.com/tos), [GDELT](https://www.gdeltproject.org/about.html)
6. **Guardian:** 비상업 기사 텍스트 API는 존재하지만 commercial 항목에 TDM·AI 관련 용례도 있어 본 프로젝트의 처리·전송 범위를 확인해야 한다. [접근 조건](https://open-platform.theguardian.com/access/)

제안: 접근, 일시 로컬 처리, 원문 저장, 외부 전송, 파생 결과 저장, 공개 표시를 각각 판정하고 허용 근거 URL·확인일·적용 플랜·만료일·원출처 예외를 기록한다. `unknown`은 `review_required`로 표시하며 법적 금지와 구분한다. 원문 저장이 필요 없는 승인된 일시 처리 경로도 설계할 수 있다. 다만 별도 근거 없이 수집·외부 전송을 활성화하지 않는다. 연구라는 이름만으로 저작권 예외가 자동 적용되지는 않으며 관할·기관 정책·이용 방식별 판단이 필요하다. **이번에는 기존 런타임 정책을 변경하지 않았다.**

## 6. 실제 응답·공개 데모 확인

아래는 직접 확인한 접근 결과다. 문서 스키마·샘플을 읽은 행은 CSV에서 `official_documentation_not_live_API`로 구분했다.

| 테스트 | 관측 | 판정 |
|---|---|---|
| 전용 키 사전 점검 | 11개 표준·별칭 환경변수 모두 없음 | 인증 API A/B 미실행 |
| GDELT Test A | 영어, 최근 1주, Gaza/Lebanon/Iran/Israel/Yemen, 최대 50건 요청 1회 → HTTP 429 | 수집 0; 속도 제한 안내; 자동 재시도 없음 |
| World News API 공식 Newsroom | HTML 200, 실제 UI는 API 키 입력 onboarding, Get Started 비활성 | 공개 무인증 기사 데모 아님 |
| NewsAPI.ai 공식 sandbox | 브라우저 접근했으나 빈 접근성 화면으로 결과 미확인 | 본문/실시간 샘플 확보 주장 불가 |
| Guardian 공식 문서 | HTML 200, 점검 페이지에 공식 공개 test key 미확인 | 인증 기사 API 호출 안 함 |
| 기존 사건 원문 URL 6개 HEAD | 5개 HTTP 200, France 24 403 | URL 접근 신호만 확인; 실제 기사 내용·날짜는 미확인 |
| Test C | A에서 신규 콘텐츠 없음 | MiniLM 재실행 생략, 성공 사례 없음 |

기본 sandbox의 네트워크 차단 후, 허용된 읽기 전용 네트워크 실행으로 위 요청을 수행했다. 차단된 로컬 실행은 공급자 API 재시도로 계산하지 않는다. 유료 뉴스 API·OpenAI·Tavily 호출은 **0회**다. 공개 확인은 GDELT GET 1회, Newsroom HTML GET 1회, Guardian 문서 GET 1회, 기존 기사 HEAD 6회이며 브라우저·문서 조사 트래픽과 구분한다. 직접 요청의 응답 시간은 CSV에 기록했다. 문서 조사 전체 소요 시간은 계측하지 않았으며 API 처리 시간으로 포장하지 않았다.

**실제 새 기사 0 / 실질 발췌 0 / 본문 0 / 신규 동일 사건 콘텐츠 확보 0.** 본문 품질(메뉴 혼입, 중복 문장, 완전성, 제목 일치), 발행일·사건 관련성·독립 원천은 평가 불가다. 품질 점수를 0점 또는 통과로 임의 생성하지 않았다. 별도 원문 테스트 데이터는 만들지 않았다. 최소 성공 기준의 실시간 콘텐츠 확인 항목과 실제 데이터 확보 성공 기준은 미충족이다.

### Test B 원문 재확인 범위

기존 V2 `top_events.json`의 대표 제목을 읽어 검색 쿼리를 자동 구성하고 설정 JSON에 보존했다. 기사 후보 식별자는 기존 데이터에서만 읽었다. 기존 사건 발생이 독립 확인되었다는 뜻은 아니다. 원문 URL·HEAD 결과는 `live_test_results.csv`에 모두 기록했다.

- 파키스탄·사우디: [Middle East Eye](https://www.middleeasteye.net/news/pakistan-sends-troops-saudi-arabia-houthi-attacks-test-new-defence-pact), [NPR](https://www.npr.org/2026/11/29/nx-s1-6057111/pakistan-to-send-troops-to-saudi-arabia-to-bolster-defenses-following-houthi-attacks), [Al Jazeera](https://www.aljazeera.com/news/2026/11/29/pakistan-sends-troops-to-saudi-arabia-to-boost-defences-against-houthis?traffic_source=rss), [Hürriyet](https://www.hurriyetdailynews.com/pakistan-to-send-troops-to-saudi-arabia-amid-houthi-attacks-229960): HEAD 200.
- 통합정부 논의: [France 24](https://www.france24.com/en/israel-s-netanyahu-and-eisenkot-meet-to-discuss-forming-unity-government): HEAD 403; [NPR](https://www.npr.org/2026/11/29/nx-s1-6057115/israels-netanyahu-and-eisenkot-meet-to-discuss-forming-unity-government): HEAD 200.

HTTP 200도 soft-404·오류 페이지 가능성이 있으므로 기사 존재 확정으로 쓰지 않았다. 403도 기사 부재를 뜻하지 않는다. 본문 접근 실패를 같은 조건으로 반복하지 않았다.

## 7. 가중치와 필수 적격 조건

내용 30 / 연구·LLM 권한 25 / 커버리지 20 / 비용 15 / 통합 10, 각 0~5점의 조사 휴리스틱을 CSV·설정에 저장했다. 내용 점수는 문서 기능, 권한 점수는 명시 근거, 비용은 후보 플랜 접근성을 평가한다. 커버리지 1점은 글로벌 색인 설명만 확인했다는 뜻이다. 특정 중동 출처 실측은 없으므로 높은 커버리지 점수를 부여하지 않았다. 단일 매체 Guardian은 다국가 커버리지 0점이다. 실제 품질·정확도 순위가 아니다.

필수 조건은 ①실제 최신 기사 ②실질 내용 ③목적에 맞는 권리 ④승인된 비용이다. 실증·예산·원출처 판단이 미완료여서 **완전 적격 서비스 0개**다. 높은 문서 기반 점수도 이 판정을 뒤집지 않는다. 상세 점수와 이유는 `api_comparison.csv`를 참조한다.

## 8. 월간 운영비 추정

전제: 30일, 수집 1회당 최신 후보 최대 50건, 주요 사건 수는 **매 수집 회차마다** 발생한다고 보수적으로 해석했다. 중복 제거·캐시 적중은 0, 검색 페이지가 요청량을 채운다고 가정한다. E=사건 수, K=사건별 기사 수, f=일 수집 횟수, R=페이지 반환 한도.

- 기본 검색 호출/일: `f × (ceil(50/R) + E × ceil(K/R))`.
- 출처별 개별 검색 민감도: `f × (ceil(50/R) + E×K)`.
- 사건 수가 회차별이 아니라 하루 총량이면 기본식은 `f×ceil(50/R) + E×ceil(K/R)`로 낮아진다.
- 본문이 검색 응답에 포함되는 플랜 전제이므로 동일 기사 상세·추출 호출을 중복 계산하지 않았다. 실제 페이지가 비거나 출처 다양성이 낮으면 비용이 증가한다.

| 공급자/플랜 | A:1회·3사건·3기사 | B:4회·5사건·4기사 | C:12회·10사건·5기사 |
|---|---:|---:|---:|
| NewsAPI.ai 기본 | 120토큰/월, $90 | 720토큰/월, $90 | 3,960토큰/월, $90 |
| NewsAPI.ai 출처별 검색 | 300토큰, $90 | 2,520토큰, $90 | 18,360토큰, $220 |
| GNews Essential 기본 | 150회/월, €49.99 | 840회, €49.99 | 4,320회, €49.99 |
| GNews 교육 승인 | 위 호출 범위 $0 상당 | 승인 기간 내 무료 | 승인 기간 내 무료 |
| NewsData.io Basic 기본 | 120크레딧/월, $199.99 | 720, $199.99 | 3,960, $199.99 |
| World News API 기본 | 4.59포인트/일, $0 | 26.8/일, $0 | 144/일, $39 |

NewsAPI.ai 무료 2,000토큰은 매월 갱신되지 않으며 실제 연구 비용을 0으로 잡을 수 없다. 위 API 토큰은 LLM 토큰이 아니다. native event 검색은 페이지당 5토큰이므로 별도 채택 시 `5×이벤트검색페이지수`를 더한다. 과거 자료 검색은 다른 단가가 적용된다. [토큰·가격](https://newsapi.ai/plans)

World News API 검색은 `1+반환기사수×0.01`포인트로 계산했다. 출처별 개별 검색 C는 624포인트/일로 Reporter 한도를 넘어, 자동 초과 과금 없는 비교값은 Journalist $379이다. Reporter 초과 과금이 켜진 경우의 산술값은 약 $50.16이나 **활성화하지 않았다**. 별도 retrieve는 기사당 0.1, extract는 2포인트(+분석 옵션 별도)라 필요할 때 추가한다. 기본 약관상 저장 제한 때문에 비용이 낮아도 최종 추천에서는 제외한다. [요금](https://worldnewsapi.com/pricing/)

메타데이터 서비스도 같은 호출 산식을 적용해 CSV에 비교했다. NewsAPI.org $449, MediaStack $24.99, TheNewsAPI $19 수준의 유료 기본 시나리오는 본문 확보를 해결하지 않는다. GDELT 무료는 보장된 운영 SLA가 아니다. Guardian 무료는 비상업 단일 매체 조건이며 TDM 범위 미확정이다. **LLM 분석 비용은 별도이며 이번 실제 사용량·비용은 0**이다. 미래 LLM 모델·입력량이 미정이므로 임의 비용을 더하지 않았다. 세금·환율·연간 약정은 제외했다.

## 9. 데이터 수집 구조 제안

| 구조 | 콘텐츠·품질 | 비용·자동화 | 권한·재사용·장기성 |
|---|---|---|---|
| A: 전문 API → 기존 발견 → 분석 | API 커버리지에 의존, 원문 품질 검증 필수 | 최신 전체 수집 비용 증가; 자동화 단순 | 권리·벤더 의존 높음, 기존 MiniLM 재사용 가능 |
| B: RSS → 기존 발견 → 사건별 API | RSS 넓은 후보와 필요한 본문을 결합 | 관심 사건만 요청; 기존 RSS/군집 코드 재사용 | 출처별 권한 분리, 본문 확보 실패는 제한 상태 유지 |
| C: RSS → 발견 → Primary → Secondary | 커버리지 보완 가능하나 동일 통신사 중복 위험 | 비용·키·오류·중복 관리 복잡 | 계약을 이중 검토, 공급자 전환 가능 |

**다음 검증의 권장 구조는 B**다. 기존 RSS·Event Discovery를 살리고 필요한 사건에만 본문 API를 붙인다. 성공 실측이 없어 B가 콘텐츠를 해결했다고 단정하지 않는다. 먼저 Primary 1개를 A/B/C 테스트하고, 실제 누락률이 확인된 뒤 C의 제한적 fallback을 추가한다. 분석 전 원천·날짜·동일 사건·본문 품질·외부 전송 권한을 확인하며 제목-only 사건은 상세 분석 준비로 승격하지 않는다.

## 10. 사용자가 발급할 키와 다음 실행

### 1순위 NewsAPI.ai

[가입](https://newsapi.ai/register) → 학술/회사 이메일 인증 → 계정 API 키 확인 → 프로젝트 루트의 `.env`에 `NEWSAPI_AI_API_KEY` 입력. 일회 무료 평가에는 카드가 필요 없다. **평가 실험과 실제 연구를 분리**하며 실제 연구 전 5K $90 플랜 또는 별도 연구 계약을 사용자가 결정한다. 기존 코드의 `EVENT_REGISTRY_API_KEY` 별칭과 혼동하지 않게 하나를 정한다.

키 발급 후: 최근 7일 영어 중동 최신 기사 최대 50건, 원문 `body` 길이 및 오염 검수, 서로 다른 출처·국가 확인 → 기존 사건 대표 제목 기반 두 검색 → A 기사로 기존 MiniLM 후보 확인. 우선 기사 검색을 쓰며 유료 native event 호출은 별도 예산 승인 후 검토한다. 무료 평가 데이터로 실제 연구 결과를 발표하지 않는다.

### 2순위 GNews 교육 프로그램

[공식 사이트의 Sign up](https://gnews.io/)에서 무료 가입 → [교육 신청](https://gnews.io/student-education)에 본인 기관·연구 목적·기간 제출 → 승인/만료일 확인 → dashboard 키를 `GNEWS_API_KEY`로 설정. 기관 이메일이 심사를 돕는다. 교육 승인이 없으면 일반 무료는 250자·지연 제한이고 본문 실험과 동등하지 않다. 유료 Essential €49.99, 10일 체험은 카드 및 이후 결제 조건이 있어 사용자 결정 전 시작하지 않는다.

키 발급 후: 교육/Essential 권한으로 최신 50건을 25건씩 최대 두 페이지 수집, 2개 기존 사건 검색, source.country와 원문 URL을 후검증한다. 합리적 임시 캐시와 영구 연구 데이터셋을 구분하고 외부 LLM 전송·파생 결과 이용 범위를 공급자에 확인한다.

### 3순위 NewsData.io (서면 확인 후)

[공식 사이트](https://newsdata.io/)에서 가입 및 dashboard 키 발급 → `NEWSDATA_API_KEY` 설정. Basic $199.99를 바로 결제하지 않는다. 본문 권한과 v2 지원, 무료의 48시간/30일 차이, 원문·파생 저장·외부 LLM·공개 앱 조건, 카드/학술 승인 여부를 먼저 문의한다. 무료 플랜은 내용 미제공 필드를 실제 본문으로 잘못 집계하지 않는다.

키 발급 후: v2 `content=1`, `source_url`, `next_page` 기준으로 schema·플랜 접근 확인, 허용 범위에서 7일/최대50건 및 두 사건 검색을 수행한다. 인공지능 생성 summary를 원문 발췌로 사용하지 않는다.

각 키는 사용자가 `.env`에 직접 입력한다. 키를 메시지·로그에 붙이지 않는다. 후속 실제 테스트는 페이지/호출 상한, 자동 재시도 금지, 저장·외부 전송 분리 조건을 정하고 수행한다. 아직 신규 API collector를 구현하거나 활성화하지 않았다.

## 11. 산출물과 보존 확인

생성 파일 6개:

- `docs/news_api_feasibility.md`
- `outputs/evaluation/news_api_feasibility/api_comparison.csv`
- `outputs/evaluation/news_api_feasibility/pricing_comparison.csv`
- `outputs/evaluation/news_api_feasibility/content_permission_review.csv`
- `outputs/evaluation/news_api_feasibility/live_test_results.csv`
- `configs/news_api_candidates.json`

원문 데이터 추가 저장 없음. 기존 코드·Notebook·설정·문서·결과·API 키 파일은 변경하지 않았다. CSV 4개(9/36/54/28행)와 JSON 파싱, 비용 산술 검사를 통과했다. 사전 해시를 기록한 기존 파일 205개의 내용이 모두 보존됐음을 확인했다. 코드 변경이 없어 기존 146개 테스트를 이번 작업의 신규 성과로 재집계하지 않았다. Git의 기존 삭제/미추적 상태는 이번 작업 전에 이미 있었으며 commit/push하지 않았다.

미해결: 인증 실시간 본문, 선택 언론사 커버리지, 뉴스 품질·동일 사건 다언론 내용, 독립 원천, 원출처 권리, 외부 LLM 범위, 실제 허용 예산. **키 발급과 다음 지시를 기다린다.**
