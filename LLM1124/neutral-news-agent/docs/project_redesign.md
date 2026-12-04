# 최신 뉴스 기반 사건 발견으로의 개발 방향 변경

기록일: 2026-11-30 (Asia/Seoul).

프로젝트 제목은 **LLM 기반 다국가·다언론 뉴스 비교 및 중립적 정보 제공 에이전트 — 중동 분쟁 뉴스를 중심으로**다. 기존 제안서 원본과 01~03 Notebook, OpenAI/Tavily 실험, 참고 데이터는 보존한다. 이 문서는 사용자가 명시한 방향 변경을 기록하며 기존 제안서를 대체 편집하지 않는다.

## 변경된 흐름과 이번 구현 범위

기존의 `사용자 사건 입력 → 언론사별 기사 강제 검색`에서 `최신 뉴스 자동 수집 → 동일 사건 후보 군집화 → 주요 사건 순위`로 전환했다. 동일 국가·모든 언론사 확보를 강제하지 않는다. 전체 계획은 News Collection → Event Clustering → Event Ranking → Article Analysis → Framing Comparison → Cross-Verification → Neutral Information Synthesis → News Dashboard다.

이번 구현은 앞의 세 단계다. 사실·주장·해석 추출, 프레이밍 분석, 교차검증, 중립적 정보 종합, LangGraph 및 Streamlit은 구현하지 않았다. 피드의 사건 후보를 발견하는 것과 후속 기사 전체 분석 준비는 별개다.

## 출처 조사와 선택

설정은 `configs/media_sources_v2.json`에 별도로 저장했다. 기존 설정은 수정하지 않았다. 정치적 성향과 편집 독립성은 모두 `unknown`이며 아래 국가 구분은 설정된 매체의 출처 맥락이다. 이를 중립성이나 독립 보도의 증거로 사용하지 않는다. 대체 후보는 조사 목록이며 접근성·권한이 모두 확인된 매체라는 뜻이 아니다.

| 우선 국가 | 이번 활성 출처 | 대체 검토 후보 | 선정·제약 근거 |
|---|---|---|---|
| 이스라엘 | Times of Israel, Jerusalem Post | Ynetnews, Haaretz English | 영어 보도, 기존 모듈 재사용. JPost는 공식 RSS 목록과 RSS 활용 약관 확인. ToI 직접 접근 제한은 우회하지 않음. |
| 미국 | The Hill, NPR | PBS NewsHour | 영어 정치·국제 보도. NPR 공식 World RSS 활용. Hill 직접 접근은 403으로 보류. |
| 팔레스타인 | WAFA | Ma’an, Quds News Network | WAFA 공식 뉴스 목록의 날짜 활용. 정부 공식 통신사를 독립 중도 언론사로 취급하지 않음. 대체 후보의 영어 제공·운영 위치·권한은 추가 확인 필요. |
| 사우디아라비아 | Arab News | Saudi Gazette | 영어 지역 보도와 공개 목록. 실제 기간 적합 기사 확보 실패는 그대로 기록. |
| 튀르키예 | Hürriyet Daily News, Anadolu | Daily Sabah, TRT World | 영어 지역 보도·공식 목록/RSS 후보. 국가 관련 통신사·방송의 독립성을 추정하지 않음. |
| 추가 국가 | BBC(영국), Al Jazeera English(카타르) | 향후 재검토 | 국가 확보 강제 대신 접근 가능한 공식 RSS로 실제 다양성 확보. 영국·카타르 기사를 사우디·튀르키예 기사로 계산하지 않음. |

Reuters와 AP는 `cross_verification` 역할의 비활성 출처로 예약했다. 다른 매체의 명시적 통신사 저자 표시는 `wire_service`로 보존한다. 미표시는 자체 취재나 독립성의 증거가 아니다.

조사 근거와 공식 경로:

- [JPost 공식 RSS 목록](https://www.jpost.com/rss), [RSS 활용을 포함한 약관](https://www.jpost.com/landedpages/termsofservice.aspx).
- [Times of Israel 공식 사이트](https://www.timesofisrael.com/), [약관](https://www.timesofisrael.com/terms/).
- [NPR World 공식 RSS](https://feeds.npr.org/1004/rss.xml), [WAFA 공식 목록](https://english.wafa.ps/).
- [Arab News](https://www.arabnews.com/), [약관](https://www.arabnews.com/node/51204), [Saudi Gazette](https://saudigazette.com.sa/).
- [Hürriyet Daily News](https://www.hurriyetdailynews.com/), [Anadolu 공식 RSS](https://www.aa.com.tr/en/rss/default?cat=world).
- [BBC Middle East 공식 RSS](https://feeds.bbci.co.uk/news/world/middle_east/rss.xml), [Al Jazeera 공식 RSS](https://www.aljazeera.com/xml/rss/all.xml).

## 수집과 권한 경계

실행 시작 시각을 `as_of`로 고정하고 날짜 디렉터리는 한국 시각을 사용한다. 최근 7일을 우선하며 50건·최소 3개 국가가 부족하면 기존 공식 메타데이터를 최대 30일까지 재검토한다. 확대 이유와 미래 날짜 제외를 기록한다. RSS는 보통 최신 일부만 제공하므로 30일 확대가 30일 전체 아카이브 수집을 뜻하지 않는다. 출처별 최대 20건이다.

공식 RSS → 공식 뉴스 목록/API → Tavily → OpenAI 순서를 따른다. 이번에는 공식 API 계약이나 API 키가 있는 언론사 API는 없었다. 공식 메타데이터 46건 이후 Tavily basic 검색 2회로 부족분을 보완했다. OpenAI 보조 검색과 임베딩 API는 0회다. Tavily는 무료 Researcher 잔여량을 먼저 확인하며 최대 10회, 자동 재시도·결제·충전 없이 목표 달성 후 중단한다. `content` 및 전체 응답 원문은 저장하지 않는다.

RSS `pubDate/published`와 공식 목록의 기사 카드 내 유일한 게시 날짜를 확인한다. Atom `updated`, HTTP 수정 시각, 검색 날짜 필터를 게시일로 대체하지 않는다. WAFA의 원문 게시 날짜에는 시간대가 없어 `Asia/Hebron` 지역 설정을 적용했다는 근거를 별도 기록한다. 이는 날짜 표시는 공식 출처 확인, 시간대는 명시적 지역 설정이라는 구분이다. Tavily 날짜만 있는 기사 6건은 `date_verified=false`로 보존하고 군집화에서 보류했다.

URL은 실제 도메인, 리디렉션, 추적 파라미터를 검사한다. 추적 파라미터 정리 URL을 출판사가 확인한 canonical로 주장하지 않는다. AMP 변형을 임의로 같은 기사로 병합하지 않는다. 제목이 유사한 다른 언론사의 기사도 URL 중복으로 제거하지 않는다.

설명과 인용은 기본적으로 저장하지 않는다. JPost의 명시적 RSS 활용 범위에 해당하는 짧은 RSS 설명만 최대 35단어로 보존했다. 이 `storage_permission=allowed`는 해당 피드 설명의 저장 범위이며 기사 전체 본문 또는 외부 LLM 전송의 포괄 허가가 아니다. 전체 본문 처리·저장·외부 전송 권한은 확인되지 않았다. `available_excerpt`는 비워 두었다. 로컬 임베딩은 제목과 허용된 RSS 설명만 처리한다.

robots.txt는 이용 라이선스가 아니며 제한·403·사전 시간 초과는 우회하거나 자동 재시도하지 않는다. 초기 접근성 조사와 실제 수집의 HTTP 기록은 API 호출 수와 별도다. BBC 공식 RSS의 `bbci.co.uk` 호스트가 최초 허용 목록에서 빠진 설정 오류는 실제 요청 전 검증에서 발견해 수정했다.

## 군집화와 임계값

기존 환경에는 scikit-learn, Sentence Transformers, matplotlib가 없어 프로젝트 `.venv`에만 설치했다. 버전과 전이 의존성은 `requirements-event-discovery.txt`에 기록했다. 기존 `requirements.txt`는 보존한다. Sentence Transformers 6.3.0, scikit-learn 1.9.1, torch 2.15.0, matplotlib 3.11.2를 사용했다. 설치 중 `.venv`의 setuptools는 65.5.0에서 84.2.1로 갱신됐다. 전역 환경은 변경하지 않았다.

Baseline은 제목·허용 설명의 단어/2-gram TF-IDF cosine과 complete-linkage다. 개선 모델은 로컬 [all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2) 384차원 임베딩이다. 모델은 Apache-2.0이며 revision `1110a243fdf4706b3f48f1d95db1a4f5529b4d41`을 `.venv/models/`에 고정했다. 원격 코드 실행과 외부 임베딩 API를 사용하지 않는다.

개선 결합 점수는 의미 유사도 80%, TF-IDF 20%다. 보도 시점 72시간, 공유 행위자·행동, 세부 장소 충돌 규칙을 추가한다. complete-linkage로 유사 기사 사슬에 따른 오병합을 줄인다. 규칙은 영어 사전 기반이며 고유명사 인식 모델이나 검증된 사건 식별기가 아니다. 누락·과분리가 가능하다. 같은 Gaza/Israel 키워드만으로 병합하지 않으며 singleton은 미분류로 유지한다.

Baseline 0.25/0.35/0.45/0.55, 개선 모델 0.55/0.60/0.65/0.70/0.75/0.80을 비교했다. 실제 NPR·Al Jazeera 파병 보도 쌍은 의미 유사도 0.953, 결합 점수 0.819다. 0.55~0.65에서 추가로 병합되는 BBC 피살 보도 쌍은 점수 0.686이며 제목만으로 동일 피해자·발생일을 확정하기 어려워, 이번 표본에서는 0.70을 보수적 초기값으로 선택했다. 0.70~0.80 결과는 동일했다. 이는 최적값 검증이 아니다.

낮은 Baseline 임계값에서도 다국가 후보 1개가 나왔다. 따라서 개선 모델이 정확도나 사건 수를 높였다고 주장하지 않는다. 비교표는 기술통계이며 정답이 없어 정확도·Precision·Recall은 산출하지 않았다. 검토용 실제 기사 쌍의 `review_label/reviewer`는 비워 두었다.

## 순위와 독립성

출처 다양성 30%, 국가 다양성 25%, 최신성 25%, 일관성 20%를 사용한다. 출처는 명시적 동일 통신사 원천을 묶은 메타데이터 원천 수/관측 최댓값, 국가는 국가 수/관측 최댓값, 최신성은 `exp(-경과일/7)`, 일관성은 군집 내 쌍 결합 유사도 평균이다. singleton 일관성은 0이다. 독립 출처 수는 확인되지 않으면 null이며 보너스를 주지 않는다. 원천 수를 독립 취재 수로 해석하지 않는다.

Tier A는 3개 이상 국가, B는 2개, C는 단일 국가다. A를 우선하고 B를 보완하며, A/B가 5개보다 적으면 실제 수만 표시한다. C를 다국가 비교로 표시하지 않는다. 보도량·국가 다양성·점수는 사실성이나 사회적 중요도의 검증 지표가 아니다. `event_date`는 가장 이른 기사 발행일이지 사건 발생일 확인이 아니다.

## 이번 실행 상태와 다음 단계

최종 메타데이터는 7개 언론사·5개 국가 52건이다. 날짜가 공식 출처로 확인된 46건을 군집화했으며 나머지 6건은 보류했다. 선택 임계값에서 45개 후보(미분류 singleton 44개 포함), 다국가 Tier B 사건 1개를 발견했다. 주요 사건 목록은 1개이며 Top 5를 가상 사건으로 채우지 않았다. Tier A는 0개다.

사건 후보는 NPR과 Al Jazeera의 파키스탄 병력 사우디아라비아 파견 보도다. 두 매체의 독립 취재 여부는 unknown이다. 동일 제목 수준의 사건 발견과 실제 파견 사실 검증을 구분한다. 모든 사건의 `analysis_ready=false`다. 일부 JPost RSS 설명은 추가 기사 내용의 짧은 근거이지만 이 다국가 Top 사건의 기사 전체 분석 근거는 확보되지 않았다.

최소 수집·다국가 사건 후보 발견·순위 생성 목표는 충족했다. 3개 이상 국가 사건 3개, Top 5, 본문 분석 준비라는 이상적 목표는 미달이다. 다음 단계에서는 실제 기사 쌍에 대한 사람의 동일 사건 검토, 사우디·튀르키예 출처의 날짜 확인, 통신사 원천 확인, 사건별 허용된 내용 근거 확보와 권한 검토가 필요하다. 현재 결과를 기사 전체 분석 또는 중립적 종합 완료로 사용하면 안 된다.

실행 자료는 `data/raw/latest_news/2026-11-30/`, `data/processed/latest_news/2026-11-30/`, `outputs/evaluation/event_discovery/2026-11-30/` 및 날짜별 수집/군집화 로그에 저장한다. Git commit/push는 수행하지 않는다.

## 실행 검증

04 Notebook의 코드 셀 9개와 05 Notebook의 코드 셀 11개를 순서대로 실행해 저장했다. 실제 셀 타임스탬프 기준 실행 시간은 각각 14.265초, 9.376초다. 사전 접근성 조사·공식 메타데이터 체크포인트 수집·패키지 및 모델 다운로드 시간은 이 Notebook 실행 시간에 포함하지 않는다.

`PYTHONPATH=src .venv/bin/python -m unittest discover -s tests -p 'test_*.py'` 결과는 105개 통과, 종료 코드 0이다. `.venv/bin/python -m pip check`도 종료 코드 0이다. 기존 84개 테스트를 포함해 날짜·권한·URL·중복·기간 제한·동일 사건 요소·연쇄 병합 방지·통신사 원천 중복·순위 적격성 등을 검사했다. 시각화 8개 이미지 파일을 검증하고 국가별 집계·유사도·순위 그림을 육안 확인했다.

기존 파일 63개와 참고 데이터 사본 2,330개가 보존 검사를 통과했다. 저장소의 LFS 포인터 2,193개는 포인터 파일 자체와 데이터 파일의 해시가 다른 점을 구분해 oid·크기로 확인했다. 키 및 전체 본문 필드 노출 검사에서 검출은 없었다. 상세 근거는 `outputs/logs/event_discovery_verification_2026-11-30.json`에 있다.
