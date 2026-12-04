"""Labels for public UI; technical detail views retain original identifiers."""

LABELS = {
    'ATTRIBUTED_CLAIM':'출처가 명시된 주장','SINGLE_SOURCE_SUPPORTED':'단일 원천 지지',
    'CORROBORATED':'복수 독립 원천 지지','INSUFFICIENT_EVIDENCE':'근거 부족',
    'CONFLICTING':'상충하는 정보','UNSUPPORTED':'지지 근거 없음',
    'publisher_authored_press_release_lead':'기관 공식 보도자료 도입부',
    'single_official_origin':'단일 공식 발표 원천','govuk':'영국 외무부(FCDO)',
    'exact_release_origin_and_extractive_text':'공식 발표와 인용 범위 일치',
    'A_openai_structured_planner':'구조화 근거 선택','C_template':'규칙 기반 근거 선택',
    'phase07_rules':'규칙 기반 분석','Conflict':'갈등','Humanitarian':'인도주의',
    'independence_unknown':'독립성 미확인','probable_duplicate':'동일 원천 의심',
    'syndicated_reporting':'통신사 재배포','GOV.UK · FCDO':'영국 외무부(FCDO)',
    'gaza':'가자지구','syria':'시리아','israel':'이스라엘','palestine':'팔레스타인',
    'iran':'이란','lebanon':'레바논','yemen':'예멘','Middle East':'중동',
    'insufficient_licensed_same_event_evidence':'같은 사건을 다룬 사용 가능 근거 부족',
    'synthesis':'브리핑 생성','openai':'한국어 모델 처리','analysis':'자료 분석',
    'localization':'한국어 번역 및 검수',
    'detail_not_requested':'이번 배치에서 상세 조회 제외',
    'provider_id_missing':'제공자 상세 조회 ID 없음',
    'derived_public_display_unknown':'앱 표시 권한 미확인',
    'temporary_processing_permission_unknown':'일시 로컬 처리 권한 미확인',
    'detail_identity_mismatch':'상세 응답과 기사 메타데이터 불일치',
    'content_quality_rejected':'콘텐츠 품질 검사 미통과',
    'no_verified_licensed_article_text':'분석에 사용할 수 있는 이용 허가 기사 텍스트 부족',
    'no_independently_supported_publishable_claim':'독립 원천으로 지지된 진술 부족',
}


def label(value, default='미확인'):
    return LABELS.get(value, default)


def source_scope(value):
    if not value:
        return '분석 범위 미확인'
    if any('가' <= c <= '힣' for c in value):
        return value
    return label(value,'제한된 범위의 자료')


def source_name(value):
    return label(value,value)


def citation_label(identifier, position):
    return '제목 근거' if identifier=='title' else f'본문 근거 {position:02d}'


def coverage(story):
    officials = sum(ref.get('kind')=='official' for ref in story.get('sources', []))
    count = []
    if officials:
        count.append(f'공식 발표 {officials}건')
    if story.get('article_count'):
        count.extend([f'언론 기사 {story["article_count"]}건',f'언론사 {story.get("media_count",0)}곳',
                      f'언론사 소재국 {story.get("country_count",0)}곳'])
    count.append(f'독립 원천 {story.get("confirmed_independent_origin_count") or 0}곳 확인'
                 if story.get('confirmed_independent_origin_count') else '독립 교차검증 미완료')
    return count
