# Phase 07: 실제 기사 콘텐츠 기반 로컬 프레이밍 비교

실행일: 2026-11-30 (Asia/Seoul). 비공개 로컬 파이프라인 평가이며 원문 영구 저장·외부 LLM 전송·공개 뉴스 생성은 하지 않았다. 추가 뉴스 API 조사나 업체 문의 없이 기존 조사·실험 결과를 재사용했다.

## 1. 실제 수행 결과

- 사건: **Israel's Netanyahu and Eisenkot meet to discuss forming unity government**
- 실제 저장된 사건 ID: `event_c13e1ed69cd00ede`. 이전 실험의 NewsAPI.ai 단독 다국가 사건 후보를 그대로 읽었다. 새 사건·기사 ID나 URL을 만들지 않았다.
- 대상: 10개 매체, 확인된 소재국5개와 국가 미확인1개 매체. 확인 국가: 미국·영국·한국·뉴질랜드·캐나다.
- 기사 URI10개 일괄 조회1회로 실제 텍스트10개를 재확보했다. 메타데이터만으로 본문을 분석하지 않았다.
- 10개 모두 동일 URL/제목·제공자 발행일·사건 행위자/행동·로컬 내용 검사를 통과해 **Engine B 로컬 규칙 분석**을 실행했다.
- Fact Candidate36개, Claim 후보6개, Interpretation0개. 공통 행위자/행동/시제 패턴7개, 상충 주장 후보0개.
- AP 표기 기반 재배포6개, 본문 유사도 기반 중복 의심1개, 독립성 미확인3개. 독립 취재를 확정한 기사는0개이며 실제 독립 원출처 수는 **unknown/null**이다.
- 기사 원문·인용문 보관0, 외부 LLM 전송0. 최종 사실 검증·중립 뉴스 생성은 수행하지 않았다.

**최소 목표는 비공개 규칙 기반 평가 범위에서 수행했다.** 의미가 검증된 완전한 명제, 독립적인 사실 근거, 전체 기사 프레이밍까지 완료한 것은 아니다. 숫자는 추출·비교 규칙의 결과이지 사실 수·정확도 점수가 아니다.

## 2. 기존 데이터와 실행 환경

직접 확인한 자료는 `docs/news_api_live_experiment.md`, `notebooks/06_news_api_live_experiment.ipynb`(실행된 코드 Cell12개), 기존 정규화 메타데이터·발견 사건·권한 필드다. 기존 `.venv` Python3.11과 로컬 `all-MiniLM-L6-v2`를 재사용했다. 프로젝트 모델 디렉터리에 생성형 로컬 LLM은 없었고 새 모델·라이브러리를 설치하지 않았다. 기존 OpenAI SDK3.60.0의 Responses `parse(text_format=...)` 지원은 로컬 소스로 확인했다.

기존 `headline_framing_analysis`의 규칙·프레임 사전, `expanded_elements`, URL 정규화 및 콘텐츠 품질 검사를 재사용했다. 제목 분석 전용 기존 스키마는 저장 허가가 있어야 텍스트를 받으므로 강제로 완화하지 않고 이번 단계에 **RAM 처리 + 파생 결과 스키마**를 별도로 추가했다.

## 3. 일괄 재확보와 검증

기존 provider article URI 목록으로 `article/getArticle`, `resultType=info`, `infoArticleBodyLen=-1`을 요청했다. URL 검색·최신 뉴스 전체 검색·GNews 재검색을 반복하지 않았다. 실제 응답은 URI별 info 구조였고10개 모두 본문이 있었다.

검증 항목은 원문 URL 정규화 일치, 이전/현재 제목 용어 일치, 본문의 제목 용어·사건 주요 인물/행동 신호, API 발행일 날짜 일치, 본문 길이, 문장 종결부호 비율, 잘림 표시, 광고·메뉴, 중복 문장이다. 10/10 통과지만 **의미적 제목-본문 지지, 독립적인 출판사 발행일, 전체 본문 완전성은 미검증**이다. 검색 API의 본문 요청 옵션 -1만으로 Full Article로 승격하지 않았다. 84단어인 짧은 텍스트도 실질적인 부분 내용으로 한정했다.

| 매체 | 국가 | 단어수 | Fact 후보 | Claim 후보 | Interpretation | 관측 프레임 |
| --- | --- | --- | --- | --- | --- | --- |
| Union-Bulletin | United States | 506 | 5 | 1 | 0 | Conflict; Political; Responsibility / Attribution; Security / Military |
| The Washington Sun | 미확인 | 493 | 4 | 1 | 0 | Conflict; Political; Responsibility / Attribution; Security / Military |
| The Argus | United Kingdom | 451 | 4 | 1 | 0 | Conflict; Political; Responsibility / Attribution; Security / Military |
| KSAT | United States | 487 | 4 | 1 | 0 | Conflict; Political; Responsibility / Attribution; Security / Military |
| The Korea Times | South Korea | 325 | 3 | 1 | 0 | Conflict; Political; Responsibility / Attribution; Security / Military |
| AccessWDUN | United States | 586 | 5 | 1 | 0 | Conflict; Political; Responsibility / Attribution; Security / Military |
| The Irish News | United Kingdom | 294 | 4 | 0 | 0 | Conflict; Political; Security / Military |
| Stuff | New Zealand | 205 | 2 | 0 | 0 | Political |
| Eagle-Tribune | United States | 307 | 4 | 0 | 0 | Conflict; Political; Security / Military |
| thespec.com | Canada | 84 | 1 | 0 | 0 | Political |

평균 373.8단어, 중앙값 388.0단어, 범위 84~586단어다. 설명·부제목은 이번 응답에서 분석 입력으로 사용하지 않았다. 원문 URL·제공자 ID·날짜·매체·소재국과 저자/통신사 평가는 개별 JSON/CSV에 기록했다.

국가별 기사 수: United States4개, 미확인1개, United Kingdom2개, South Korea1개, New Zealand1개, Canada1개. 미확인 소재국은5개국 집계에서 제외했다. 매체의 소재국을 사건 발생국이나 그 국가 전체의 관점으로 해석하지 않았다.

## 4. 원출처·재배포 및 독립성

TF-IDF(1~2gram), 문장별110단어 청크 MiniLM 평균, 동일 문장 비율, 문장 배열 순서를 실제 RAM 본문에서 계산했다. 유사도90%와 짧은 쪽 문장 공유55% 이상을 함께 만족할 때 중복 의심 연결을 만들었으며 **유사도만으로 독립 취재를 확인하지 않았다**.

- Associated Press 표기: Union-Bulletin, The Washington Sun, KSAT, The Korea Times는 저자 메타데이터; Eagle-Tribune·thespec.com은 AP dateline 표기 근거다. 총6개를 syndicated_reporting으로 분류했다.
- AccessWDUN은 AP URL 경로 신호가 있으나 저자/원취재를 확정하지 않고 probable_duplicate로 두었다.
- The Argus, The Irish News, Stuff는 independence_unknown이다. 표기가 없다는 이유로 independent_reporting으로 올리지 않았다.
- 독립 취재 확정0, shared_primary_source 확정0. 이는 실제로 독립 취재가 없다고 증명한 것이 아니라 이번 근거로 확정하지 못했다는 뜻이다.

같은 AP 기사 및 AP 기사와 중복 의심으로 연결된 기사는 같은 **의존성 연결 그룹**으로 묶었다. AP6개와 중복 의심1개가 하나의 의존 그룹이며 나머지3개는 미확인 그룹이다. 이를 독립 원천4개로 계산하지 않았다. 독립 원천 수 필드는 null이다. 모든 공통 정보 후보에 의존 그룹을 연결해 같은 통신사 반복이 독립 검증으로 사용되지 않도록 했다.

## 5. 분석 엔진과 권한 경계

| 엔진 | 구현 | 이번 실행 |
|---|---|---|
| A OpenAI Structured Analysis | 명시적 외부 전송 allowed인 입력만 Pydantic Structured Outputs, gpt-5.4-mini, max_retries=0, 최대10회 예약 | 0개·0회 |
| B Local Analysis | 문장 분리·기존 행위자/프레임 규칙·실제 본문 위치를 사용 | 10개 |
| C Restricted / Insufficient | 일시 로컬 처리 미허가, 품질/동일성 실패, 입력 미확보 시 동일 스키마의 skip 및 사유 | 0개; 합성 경계 테스트로 분기 검증 |

각 기사에서 일시 로컬 처리·원문 보관·외부 전송·파생 결과 보관·표시를 독립 관리했다. 기존 conditional 로컬 처리 조건이 **비공개 API·프로토타입 파이프라인 평가** 범위에서 충족되는 자료만 처리했다. 이를 실제 대학 연구·공개 서비스 허가로 확대하지 않았다. 외부 전송은 unknown이므로 OpenAI에 보내지 않았다.

원문 저장은 unknown → 원문·인용문 저장0. 파생 지표·분류·분석용 통제 표현·근거 위치만 평가 범위에서 저장했다. 표시 권한은 미확인으로 공개 서비스에 내보내지 않았다. 기존 [NewsAPI.ai 이용 조건](https://newsapi.ai/terms)과 앞 단계 검토를 재사용했으며 업체 답변을 개발의 선행조건으로 두지 않았다.

## 6. 실제 프레이밍 관찰과 한계

모든 매체에서 Political 어휘 신호를 관측했다. Union-Bulletin·The Washington Sun·The Argus·KSAT·The Korea Times·AccessWDUN은 Conflict, Security/Military 및 귀속 관련 어휘 신호도 포함했다. The Irish News·Eagle-Tribune은 Political/Conflict/Security, Stuff·thespec.com의 확보 텍스트는 Political만 관측됐다.

이 차이는 재배포 편집·문서 길이·부분 본문 범위에서도 발생할 수 있다. 예를 들어 Stuff205단어·thespec.com84단어에서 군사 표현을 찾지 못했다는 것은 해당 기사 전체에서 의도적으로 배제했다는 뜻이 아니다. 프레임 신호 횟수는 길이에 영향을 받으며, 이를 국가/매체의 편향 점수로 사용하지 않았다. Political 신호는 매체별1~10개 문장에서 관측됐다.

주요 행위자·인용 주체·배경·핵심 행동·시제·책임 관련 표현·평가/감정/불확실성·원인/결과 후보에는 해당 문장 근거 ID를 붙였다. 원인·결과 항목은 because/after 등의 **어휘적 후보**이지 인과관계 판정이 아니다. `said`를 찾았다고 책임의 주체나 발언자를 추정하지 않았다. 외교/인도주의/경제 등 다른 프레임을 결과 수 충족을 위해 추가하지 않았다.

## 7. Fact / Claim / Interpretation

- Fact Candidate **36개**: 기사 내 행위자·행동·시제 패턴으로 분류한 항목이다. 검증된 사실36개도, 독립된 의미 명제36개도 아니다.
- Claim 후보 **6개**: 보고/발언 어휘가 붙은 행위 패턴이다. 이6개의 정확한 귀속 주체는 규칙으로 확정하지 못해 `attributed_to=null`로 남겼다. 다른 문장에서 Netanyahu라는 이름이 보인다는 이유로 해당 주장에 연결하지 않았다.
- Interpretation **0개**: 이번 규칙이 추출한 항목이 없다는 뜻이며 원문에 해석이 전혀 없다는 결론이 아니다.

원문 문장을 저장할 허가가 없으므로 `statement`는 원문 문장 복사가 아니라 행위자·행동·시제의 **통제된 분석용 표현**이다. 예: action category=meeting/coalition_proposal, observed actors=Eisenkot/Israel/Netanyahu, temporal wording=past_tense_report_not_verified_execution. 이는 기사 내용을 독립적으로 자연어 요약한 완전한 명제가 아니다. 해당 제한을 모든 항목에 기록했다.

각 항목은 statement_id/article_id/event_id/type/attributed_to/source_url/evidence_id/evidence_scope/method/support_status/uncertainty/limitations를 포함한다. 근거는 문장 번호·문자 오프셋·재확보 시각이다. 원문에서 위치가 확인된 근거 포인터109개, 진술-근거 ID 연결42개를 검사했다. **문자열 위치 일치는 의미적 지지가 아니다.** 의미 지지는 모두 미검증 상태다.

원문 스냅샷·인용문·본문 해시는 저장하지 않아 향후 원문이 바뀌면 오프셋이 달라질 수 있다. Phase08은 기사 URI와 재확보 시각을 사용해 다시 연결하고 개별 명제의 의미를 검토해야 한다. 기존 메타데이터만으로 원문을 복원했다고 주장하지 않는다.

## 8. 공통 정보·상충 후보·사건 비교

공통 후보7개는 여러 매체에서 반복된 행위자/행동/시제 규칙 패턴이다. 미디어별 정보 후보0개이며 상충 주장 후보0개다. AP 재배포의 반복을 실제 교차검증으로 승격하지 않았다. 부분 문서의 시제·어휘 차이만으로 상반된 주장이라는 결과를 만들지 않았다.

**상충 주장 탐지는 제한적이다.** 이번 엔진은 의미적으로 정반대인 완전한 명제를 자동 확인하는 모듈을 구현/검증한 것이 아니다. 빈 후보와 수동 의미 검토 필요 상태를 반환한다. 공통 정보도 coarse pattern 수준이므로 사건이 실제 발생했다거나 모든 매체가 같은 주장을 의미한다는 결론을 내리지 않는다.

`event_framing_comparisons.json`에는 요구된 사건 ID/제목/기사·매체·국가·독립원천 수/공통 후보/매체별 정보/프레이밍 차이/주장/상충 후보/불확실성/근거/범위/엔진/한계를 저장했다. 최종 사실 검증·중립적 뉴스 생성은 다음 단계로 남겼다.

## 9. API 사용량·시간

| 항목 | 이번 Phase07 결과 |
|---|---|
| NewsAPI.ai 요청 | 3회: 사용량 확인2 + ID 일괄조회1 |
| 실제 차감 | usedTokens10 →11, **1토큰** |
| 잔량 추정 | 할당2,000 - 사용11 =1,989 |
| GNews / OpenAI / Tavily | 0 / 0 / 0 |
| 자동 결제·충전·재시도 | 없음 |
| 실제 HTTP 시간 합계 | 15.157초 |
| 최초 Notebook 실행 | 22.955초 |
| 원문 RAM 분석·저장 처리 구간 | 18.921초 |
| 최종 파생 결과 캐시 재생 | 2.443초, 추가 API0회 |

금액 청구 내역은 API에 없어 달러/유로0으로 단정하지 않았다. 확인된 가용 할당 안에서1토큰을 썼고 계정/과금 설정을 변경하지 않았다. API 토큰은 OpenAI 모델 토큰과 다르다. 후속 캐시 재생은 기존 분석 결과·유사도 행렬만 사용한 것이며 본문을 다시 분석한 실행으로 표시하지 않았다.

## 10. Notebook·시각화·생성 파일

`notebooks/07_framing_comparison.ipynb`의 코드 Cell11개를 순서대로 실제 실행했다. 각 Cell 앞에 한국어 목적·방법 설명을 넣었고 최종 출력도 저장했다. 1~2 기존 로드/대상선정,3 실제 재확보,4 품질·권한,5 독립성,6 로컬 프레이밍,7 FCI,8 매체 비교,9 공통/상충,10 준비 상태,11 시각화/저장을 실행했다.

실제 데이터로7개 그림을 만들었다. 콘텐츠 길이, TF-IDF 히트맵, 원천 분포, 프레임 유형, 행위자, FCI, 공통/상충 후보 수다. 프레임/히트맵 그림을 직접 열어 라벨·잘림을 확인했다. 모든 그림은 추출 범위와 제한을 제목에 명시했다.

![프레임 신호](../outputs/evaluation/framing_comparison/2026-11-30/media_framing_types.png)

새 코드:

- `src/schemas/framing_comparison.py`: 공통 분석·진술·근거 포인터 Pydantic 스키마
- `src/agents/content_framing_analysis.py`: A/B/C 엔진과 본문 규칙 분석
- `src/tools/content_independence.py`: 본문 유사도·원천·의존 그룹
- `src/agents/event_framing_comparison.py`: 사건별 파생 비교
- `src/agents/framing_comparison_pipeline.py`: 실행·예산·RAM 경계·저장·시각화
- `tests/test_framing_comparison.py`: 합성 경계 테스트8개

산출물은 요청한 `data/processed/framing_comparison/2026-11-30/`의 JSON7개·CSV3개, `outputs/evaluation/framing_comparison/2026-11-30/`의 비교 CSV·유사도 CSV/행렬·그림, 실행 로그 및 본 문서다. 자세한 메타데이터와 실제 URL은 `article_metadata.json`에서 확인할 수 있다. 원문 텍스트·인용문 파일은 없다.

## 11. 검증·보존 및 Phase08 판단

기존146개 + 새 합성 경계8개 = **154개 테스트 통과**. 합성 테스트는 로컬 처리와 원문 보관의 분리, 외부 전송 미허가 시 무호출, 대명사 귀속 미추정, 원문 문장 미보관, 반복 진술 미검증 유지 등을 검사한다. 이를 실제 기사 분석 성과로 대체하지 않았다.

기존 파일 188개 해시가 보존됐다. 기존 Notebook/결과/참고 자료·키·환경·정책 파일은 수정하지 않았다. 추가 API 조사·업체 문의·모델 다운로드·학습·Git commit/push 없음. JSON/CSV·Pydantic·근거 ID·키 노출·본문 미보관 경계를 검증했다.

**Phase08 교차검증 파이프라인 개발은 가능하다.** 연결 가능한 스키마·기사 ID·URI·근거 포인터·원천 의존 그룹이 있다. 다만 실제 사실 판정은 아직 준비되지 않았다. 독립 원천 확인, 완전한 명제 정리와 의미적 지지 검토, 필요 시 원문 재확보, 해당 범위의 이용 권한 확인이 남았다. 외부 LLM 전송·실제 교차검증·중립 요약 준비는 false로 유지했다.

이번 단계의 성과는 **실제 재확보한 기사10개를 이용한 로컬 규칙 분석과 비교**이며, 검증된 사실·편향 판정·중립 뉴스 생성은 아니다. 다음 지시를 기다린다.
