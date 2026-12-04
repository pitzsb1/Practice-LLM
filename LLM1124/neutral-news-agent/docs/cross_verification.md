# Phase 08 Cross-Verification 실행 결과

실행일: 2026-11-30 (Asia/Seoul). 비공개 로컬 API·파이프라인 평가. 새로운 뉴스 API 조사·업체 문의·모델 다운로드/학습 없이 기존 환경·권한 검토를 재사용했다. 이번 단계에서는 최종 중립적 뉴스를 생성하지 않았다.

## 1. 결론

실제 Phase07의 통합정부 논의 사건(`event_c13e1ed69cd00ede`)과 Fact Candidate36개·Claim6개를 입력으로 교차검증 파이프라인을 실행했다. 이42개는 완전한 자연어 명제가 아니라 **행위자·행동·시제의 분석 패턴**이므로 누락된 의미를 추측하지 않았다.

- 입력42개 → 행동별 원자 기록63개 → 조건이 확인된 경우만 묶은54개 군집. 중복 원자 기록9개.
- 실제 원문 기사10개를 ID 일괄 조회로 재확보하고 원천·근거 문장을 평가했다. 문맥 보정용으로 같은10개를 한 번 더 조회했으며 원문은 매번 RAM에서만 처리했다.
- 최대2라운드의 사건별 추가 검색으로 고유 후보19개를 받았다.18개는 문장 검색에 연결됐지만 이번 실행의 추가 메타데이터 보관/문맥 검증 누락 때문에 **최종 지지 판정에는 채택하지 않았다**.
- 최종 단일 원천 지지10개, 근거 부족53개. 단일 원천 지지10개는 **중복 군집1개**에 해당한다.10개의 독립 사실을 확보한 것이 아니다.
- CORROBORATED0, 확인된 독립 원천0, Claim 귀속 확인0/6, 상충 후보0. 부족한 결과를 false/UNSUPPORTED로 바꾸지 않았다.
- Phase09 구조화 입력 파일을 생성했다. **외부 LLM 뉴스 생성 준비 완료는 아니다.**

## 2. 정규화와 진술 군집

statement_id/event_id/subject/action/object/location/time/modality/negation/attribution/source_article_ids/evidence_scope를 포함하는 Pydantic 스키마를 구현했다. 부모 진술 ID·이전 근거 위치도 보존했다. 여러 행동 라벨을 분리한 것이며 복합 문장의 완전한 의미 원자화가 완료됐다는 뜻은 아니다.

초기에는 주어·목적어·부정·수치·시간이 명시되지 않은 항목을 null/미확인으로 뒀다. 재확보 후 실제 근거 문장에 있는 요소만 보완했다. 숫자·요일·날짜·장소는 원래 표현을 후보 필드에 보존했으며 발행일을 사건 발생일로 쓰지 않았다. Sunday를 임의의 절대 날짜로 바꾸지 않았다.

예정·조건부와 과거 보도를 구분했다. 특히 `met ... to form ...`에서 목적절의 to form 때문에 이미 보도된 만남을 예정으로 바꾸지 않는 테스트를 추가했다. 부정도 해당 행동의 명시적 부정 범위에서 검사했다.

확인된 주어·행동·대상·시간·장소·양태·부정·귀속·수치·진술 종류가 일치하는 경우에만 동일 조건 후보로 군집화했다. 역할·시간이 미확인인 항목은 단어/임베딩이 비슷해도 합치지 않았다. 현재 역할이 해소된 기록은13개이고 엄격한 지지를 받은 기록은10개다.

## 3. 재확보와 버전 관리

기존 저장 결과에서 article URI와 URL을 읽고 공식 `article/getArticle`의 URI 목록 조회를 사용했다. 최초 사용량 확인 후10개 일괄 조회, 이후 문맥 보정 시10개 일괄 조회를 수행했다. 전체 뉴스 검색을 반복하거나 실패 요청을 무제한 재시도하지 않았다.

이전 단계가 본문·본문 해시·수정시각 스냅샷을 저장하지 않았으므로 **동일 URI·제목·날짜·단어 수가 같아도 동일 본문이라고 확정할 수 없다**. 최초 재확보의 버전 ID·provider 수정시각·이전/현재 단어 수·동일 문서 신호를 source_origins.json에 기록했다. 변경 신호가 없더라도 exact_previous_content_equality는 null이다. 문맥 보정에는 별도 저장 시각과 조회 기록을 남겼으나 그 조회의 정확한 원문 버전/시각을 완전히 재현한다고 주장하지 않는다.

로컬 처리 조건은 기존 phase07_permissions를 재사용했다. conditional 비공개 평가 조건이 충족된 자료만 로컬 처리했다. 원문 보관·외부 전송·공개 표시 권한을 allowed로 확대하지 않았으며 원문·인용문·본문 해시는 저장하지 않았다.

## 4. 원출처와 독립성

기존 저자/통신사 표기에 더해 실제 본문의 TF-IDF, MiniLM 청크 평균, 동일 문장 비율 및 문장 배열을 재검토했다. **같은 AP 통신사라는 것과 실제 같은 보도라는 것은 별도 필드**다. AP 이름뿐 아니라 같은 문장/높은 본문 중첩이 확인된 경우 confirmed_shared_origin으로 분류했다. 해당 판정은 기계적 원천 귀속·텍스트 중첩 근거이며 사람의 원취재 조사와 다르다.

원래10개는 AP 공유 원천6개, 공유 원천 추정1개(AccessWDUN), 독립성 미확인3개다. 이 AP6개를6개의 독립 원천으로 계산하지 않았다. 추가 후보까지 문장 검색에 들어간28개에서는 confirmed_shared_origin6, probable_shared_origin7, independence_unknown15로 보수적으로 기록했다. 확인된 independent origin과 shared primary document는0이다.

같은 발언자·기관 이름만 나온다는 이유로 같은 공식 발표라고 확정하지 않았다. 공식 발표의 발표 사실과 내용의 참도 구분했다. 이번 검색에서 진위를 직접 확인할 공식 원문을 확보하지 못했다. **AP라는 확인 가능한 정보 원천1개와 확인된 독립 원천0개를 분리**했다. 독립성 미확인을 독립 취재로 승격하지 않았다.

## 5. 근거 검색 및 의미 평가 엔진

기존 all-MiniLM-L6-v2와 TF-IDF로 실제 RAM 문장을 검색했다. 부모 근거 위치와 매체별 상위 문장도 포함했다. 현재 프로젝트와 확인한 모델 캐시에 텍스트 NLI/생성형 LLM은 없었으며, 캐시에 있는 비전·음성 모델을 NLI로 사용하지 않았다. 새 모델을 받지 않았고 외부 OpenAI는 호출하지 않았다.

평가 엔진은 **로컬 명시 튜플 규칙 + 의미 유사도 검색**이다. supports는 역할·행동·대상·시간·장소·수치·부정·양태·귀속의 제한된 일치에 대한 규칙 판정이다. NLI/LLM 추론 또는 무조건적인 의미 검증으로 표현하지 않았다. 불명확한 경우 uncertain/partially_supports로 남겼다.

인접 문맥의 명시적인 미확인/부정 신호를 검사해 엄격 지지를 제한했다. 근거 문장 번호·문자 오프셋·인접 문장 번호·각 조건 검사 결과를 저장했으며 원문은 저장하지 않았다. 메타데이터와 문맥 검사가 완료되지 않은 후보는 최종 supports 근거로 사용하지 못하도록 별도 플래그로 차단했다. 부분 본문에서 찾지 못한 정보는 반박이 아니다.

최종 근거 연결 1857개: supports82, partially_supports609, uncertain93, unrelated1073. 이는 문장-원자 항목 연결 수이며 독립 진술/사실 수가 아니다. 63개 모두 검색 후보와 연결됐지만 엄격 튜플 지지가 있는 기록은10개뿐이다. 확정 반박은0개다.

## 6. Claim 귀속 및 상충 후보

Claim6개에서 같은 문장의 직접 인용/간접 보고 절, 인물·기관·소유격 office, 인접 문맥을 확인했다. **이번6개의 정확한 귀속 주체는0개 확인**했다. null/unknown을 유지했고, 기사 다른 부분에 Netanyahu가 등장한다는 이유로 주체를 채우지 않았다. 대명사나 인접 기관명을 추정하지 않았다. 발언 주체 확인과 발언 내용의 진실성은 별도다.

상충 탐지는 동일한 대상·시점·행동·양태가 묶인 경우의 명시적 부정 차이를 후보로 기록한다. 서로 다른 날짜, 발표 업데이트, 예정/완료 차이, 배경 수치, 강조점 차이를 자동 사실 충돌로 만들지 않았다. 의미적으로 결부되지 않은 수치/날짜/책임 정보는 충돌 탐지의 확정 근거로 사용하지 않았다. 실제 conflict_candidate0, CONFLICTING0이다.

이는 원문에 상충하는 정보가 절대로 없다는 증명이 아니다. 로컬 규칙이 처리할 수 없는 일반적 의미의 모순·책임 관계는 미확인이다.

## 7. 추가 검색과 수정 사항

사건 이름을 새로 입력받지 않고 저장된 사건의 인물명·발행 범위·불충분한 진술에서 쿼리를 만들었다.

1. 다른 당사국 매체: Israel 소재 출처, Netanyahu/Eisenkot 제목 조건, 기존 출처/AP 반복 제외, 최대10건.
2. 관련 발표/보도: 인물명+office, news/pr, 동일 사건 날짜 범위, 최대10건. 최대2라운드에서 종료했다.

20개 반환 중 URL 중복1개를 제외한 고유 후보19개를 받았고18개는 문장 인덱스에 포함됐다. 확인된 새 독립 원천0, 최종 지위 개선0이다. 동일 통신사/불확실한 후보만 늘었다고 CORROBORATED로 올리지 않았다.

**이번 실행에서 수정한 문제:** 첫 추가 검색 처리에서 title·발행일·provider URI를 영구 메타데이터 투영에 포함하지 않았고, 본문의 관련 기사 링크가 관련 문장 후보로 잡혔다. 최종 점검에서 이를 발견했다. 원문이 폐기된 후라 누락된 값은 복원·추정하지 않았다. 추가 검색은 반복하지 않고 원래 기사10개만 문맥 보정용으로 다시 조회했다. 추가 후보의 definitive supports는 uncertain으로 낮추고 최종 지지에서 제외했다. 재발 방지를 위해 수집 모듈에 메타데이터/버전 보존, 제목 사건 행위자 검사, 인접 문맥 검사, 최종 판정 게이트를 추가했다.

이18개는 실제 수신·검색된 URL 후보지만 정확한 제목/날짜 보관이 불완전하므로 검증 완료 기사로 보고하지 않는다. 나머지1개는 문장 인덱스에 포함되지 않았으며 당시의 세부 탈락 메타데이터가 남지 않아 추가 해석하지 않는다.

| 매체 | 원천 상태 | 원문 URL | 정확한 제목/날짜 | 최종 지지 채택 |
| --- | --- | --- | --- | --- |
| haaretz.com | independence_unknown | https://www.haaretz.com/israel-news/israel-security/2026-11-30/ty-article/.premium/bennetts-rebellion-poses-a-bigger-threat-to-eisenkot-than-netanyahu/000001a2-292b-d763-a5aa-69bf3f7c0000 | 미보관·미확인 | 아니오 |
| World Israel News | independence_unknown | https://worldisraelnews.com/unity-government-talks-collapse-as-eisenkot-rejects-netanyahus-offer/ | 미보관·미확인 | 아니오 |
| World Israel News | probable_shared_origin | https://worldisraelnews.com/after-netanyahu-eisenkot-unity-talks-significant-differences-remain-2/ | 미보관·미확인 | 아니오 |
| ynetnews | independence_unknown | https://www.ynetnews.com/article/bj6jsrtkqx | 미보관·미확인 | 아니오 |
| The Times of Israel | independence_unknown | https://www.timesofisrael.com/liveblog_entry/netanyahu-proposed-alternating-year-by-year-rotation-with-eisenkot-who-rejected-offer-likud-denies-it-report/ | 미보관·미확인 | 아니오 |
| World Israel News | probable_shared_origin | https://worldisraelnews.com/after-netanyahu-eisenkot-unity-talks-significant-differences-remain/ | 미보관·미확인 | 아니오 |
| ynetnews | independence_unknown | https://www.ynetnews.com/article/hjns3hk1qe | 미보관·미확인 | 아니오 |
| The Times of Israel | independence_unknown | https://www.timesofisrael.com/netanyahu-eisenkot-unity-talks-said-to-collapse-no-further-meetings-planned/ | 미보관·미확인 | 아니오 |
| The Times of Israel | independence_unknown | https://www.timesofisrael.com/liveblog_entry/netanyahu-eisenkot-talks-appear-to-collapse-as-likud-ministers-lash-out-at-their-rivals/ | 미보관·미확인 | 아니오 |
| The Times of Israel | independence_unknown | https://www.timesofisrael.com/netanyahus-unity-offer-is-a-trap-eisenkot-must-reject/ | 미보관·미확인 | 아니오 |
| Asian News International (ANI) | independence_unknown | https://www.aninews.in/news/world/middle-east/byachad-chair-naftali-bennett-held-secret-talks-with-emirati-leadership-in-uae-on-unity-govt-report20261130101253/ | 미보관·미확인 | 아니오 |
| Twin Cities | probable_shared_origin | https://www.twincities.com/2026/11/29/israel-unity-government-prospect-fizzles-as-netanyahu-eisenkot-talks-end-without-agreement/ | 미보관·미확인 | 아니오 |
| Telangana Today | probable_shared_origin | https://telanganatoday.com/iran-s-rial-hits-record-low-amid-sanctions | 미보관·미확인 | 아니오 |
| ynetnews | independence_unknown | https://www.ynetnews.com/article/r1lp1u5k7l | 미보관·미확인 | 아니오 |
| ironmountaindailynews.com | probable_shared_origin | https://www.ironmountaindailynews.com/news/2026/11/israel-unity-government-prospect-fizzles/ | 미보관·미확인 | 아니오 |
| Business Standard | independence_unknown | https://www.business-standard.com/world-news/spain-votes-out-pm-sanchez-as-conservative-far-right-bloc-secures-win-126113000106_1.html | 미보관·미확인 | 아니오 |
| GULF NEWS | independence_unknown | https://gulfnews.com/world/gulf/middle-east-conflict-us-strikes-iranian-vessel-in-hormuz-as-yemen-peace-push-and-netanyahu-crisis-unfold-1.500765596 | 미보관·미확인 | 아니오 |
| GULF NEWS | probable_shared_origin | https://gulfnews.com/world/mena/israel-unity-government-talks-collapse-as-netanyahu-and-eisenkot-fail-to-agree-1.500765574 | 미보관·미확인 | 아니오 |


검색 전후 비교는 **동일한 문맥 검사를 통과한 원래10개 근거만 사용한 구성과 추가 uncertain 후보를 더한 구성**을 최종 규칙으로 재계산했다. 서로 다른 시각의 완전히 동일한 본문 스냅샷 비교가 아니다. 결과는 단일 원천10/근거 부족53에서 변하지 않았다. 반복 원자 기록을 제외하면 단일 원천 핵심 튜플1개다.

## 8. 최종 상태와 실제 사례

| 상태 | 원자 기록 수 |
| --- | --- |
| CORROBORATED | 0 |
| SINGLE_SOURCE_SUPPORTED | 10 |
| ATTRIBUTED_CLAIM | 0 |
| CONFLICTING | 0 |
| INSUFFICIENT_EVIDENCE | 53 |
| UNSUPPORTED | 0 |


예시 원자 ID: `api_5c4a4e2c8284d0c0b552f79c:statement:0:atomic:0`

구조화 요소: subject=Eisenkot, action=meeting, object=Netanyahu, time=Sunday, modality=reported_past, negation=False. 만남의 subject/object는 상호적 관계를 정규화한 것이며 누가 주도했는지 추정한 것이 아니다. Sunday는 출처 문구의 상대 시간으로 보존했다.

이 튜플은 AP 표기가 확인된 재배포 자료에서 명시적인 두 인물·만남·과거 표현·요일이 맞아 **SINGLE_SOURCE_SUPPORTED**로 분류됐다. 핵심 의미는 '두 인물이 Sunday에 만났다고 AP가 보도했다' 수준의 제한된 규칙 지지다. 독립 원천 복수 확인, 정부 구성 합의 완료, 모든 주장 내용의 진실성으로 확장하지 않았다. 원래10개 중 재배포/불명 원천 기사가 더 있어도 CORROBORATED로 바뀌지 않는다.

반대로 coalition_proposal 같은 다수 항목은 정확한 역할·목적어·행동 완료·발언 귀속을 확정할 수 없어 INSUFFICIENT_EVIDENCE다. **근거 부족은 UNSUPPORTED나 false가 아니다.** 10개의 지지 상태가 같은 의미 군집에 속하므로 '검증된 사실10개'라고 보고하지 않는다.

## 9. Phase09 입력

`neutral_synthesis_input.json`에 event_id/title, corroborated_information, single_source_information, attributed_claims, conflicting_information, insufficient_evidence_information, unsupported_information을 별도 저장했다. 원천 요약·근거 참조·기존 프레이밍 비교·statement_clusters·생성 제약·한계도 포함한다.

- corroborated_information:0
- single_source_information:10개의 출처별 기록, 의미 군집1개. identified_supporting_origins에는 AP를 명시했다.
- attributed_claims/conflicting_information/unsupported_information:0
- insufficient_evidence_information:53

생성 제약: 군집별 중복 제거, 단일 원천 귀속 유지, 발언 사실과 내용의 진실성 분리, 근거 부족을 확정 사실로 쓰지 않기, 원문/인용문 미전달, 외부 전송 미허가 유지. 초기에 남은 coarse pattern과 불완전한 의미 명제도 제한을 함께 전달한다. 이번 단계에서는 중립 뉴스를 생성하지 않았다.

## 10. 호출·토큰·실행 시간

| 항목 | 결과 |
|---|---|
| NewsAPI.ai | 총7회: 사용량3 + ID 일괄조회2 + 사건별 검색2 |
| 실제 차감 | usedTokens11→15, 4토큰 |
| 가용 잔량 추정 | 총2,000 - 사용15 =1,985 |
| GNews / OpenAI / Tavily | 0 / 0 / 0 |
| 자동 결제·충전·실패 요청 재시도 | 없음 |
| 실제 HTTP 시간 합계 | 15.256초 |
| 최초13개 Cell 실행 | 25.262초 |
| 최초 처리 구간 | 21.169초 |
| 문맥 보정 처리 구간 | 3.706초, 별도 실행 |
| 최종 파생 캐시 재생 | 2.126초, 추가 API0회 |

문맥 보정의 추가 일괄조회는 처음 누락된 문맥 검사를 보완한 것이며 **추가 검색 라운드가 아니다**. 누적7회로 상한10회 안에서 종료했다. 캐시 재생을 새 본문 검증으로 표시하지 않았다. 달러 청구 내역은 API가 반환하지 않아 금액0을 단정하지 않았다. 과금/계정 설정을 바꾸지 않고 확인한 할당 안에서 실행했다.

## 11. 구현·산출물·검증

새 파일:

- `src/schemas/cross_verification.py`: 정규화·근거 관계·판정 Pydantic 스키마
- `src/agents/statement_verification.py`: 원자 분리·조건/귀속/지지 규칙·상태 분류·검색 종료 조건
- `src/tools/cross_verification_evidence.py`: 제한 API 요청·버전·원천·RAM 문장 검색
- `src/agents/cross_verification.py`: 13단계 실행·검색·Phase09 입력·저장·시각화
- `tests/test_cross_verification.py`: 합성 경계 테스트15개
- `notebooks/08_cross_verification.ipynb`, 본 문서, 실행/검증 로그

요청한 processed JSON8개, 평가 CSV4개, 실제 지표 기반 시각화6개를 저장했다. 언론사/원천 비교, 문장 근거 히트맵, 상태 분포, 원천별 지지, Claim 귀속, 검색 전후 비교다. 상태 분포와 히트맵을 직접 열어 라벨·잘림을 확인했다.

![교차검증 상태](../outputs/evaluation/cross_verification/2026-11-30/verification_status_distribution.png)

기존154개 + 신규 합성 테스트15개 = **169개 통과**. 합성 테스트는 실제 사실 검증 정답/정확도가 아니며, 예정/완료·부정·시간 차이·출처 중복·메타데이터/문맥 게이트·귀속 추정 금지·검색 종료를 검사한다. 사람 정답 데이터가 없어 Factuality/accuracy나 휴리스틱 사실 확률을 만들지 않았다.

기존 파일221개 해시를 확인했다. 기존 Phase07까지의 코드·문서·Notebook·데이터·로그·키·환경을 변경하지 않았다. 결과는 날짜별 별도 경로에 저장했고 Git commit/push 없음. 상세 검사 결과는 `outputs/logs/cross_verification_validation_2026-11-30.json`에 기록했다.

## 12. 남은 한계와 Phase09 판단

원천 독립성 확정0, Claim 귀속0, NLI/생성형 의미 판단 없음, 완전한 명제 추출이 안 된 항목 다수, 추가 검색 메타데이터/문맥 검증 누락, 원문 스냅샷 미보관이 남아 있다. 추가 기사 수나 임베딩 유사도로 이 한계를 숨기지 않았다.

**Phase09 입력 처리·중복 제거·출처 귀속을 포함한 개발은 진행 가능**하다. 다만 확정 사실을 담은 외부 LLM 뉴스 생성 또는 공개 서비스 준비 완료는 아니다. 단일 원천 항목은 AP 보도라는 귀속과 제한을 유지하고,53개 근거 부족 항목은 확정 사실에서 제외해야 한다. CORROBORATED0 상태를 그대로 전달했다.

이번 범위의 실제 파이프라인 실행은 완료했으며 다음 지시를 기다린다.
