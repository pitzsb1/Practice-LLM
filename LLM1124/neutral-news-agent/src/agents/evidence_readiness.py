def readiness(event_id,framing,analyses,factual,extraction):
    usable=[a for a in framing if a.event_id==event_id and a.processing_permission=='allowed'and a.evidence_scope!='skipped']
    completed={a.article_id for a in analyses if a.event_id==event_id and a.analysis_status.startswith('completed')}
    usable=[a for a in usable if a.article_id in completed]
    supplements=[a for a in usable if a.evidence_scope in('A2','A3')]
    content=[e for e in factual if e.event_id==event_id and e.evidence_text and e.relevance_status=='event_related_content_confirmed'and e.processing_permission=='allowed']
    roots={e.origin_group for e in content if e.origin_group and e.independence_status=='confirmed_independent_origin'}
    factual_ready=bool(content);cross=factual_ready and len(roots)>=2
    return {'event_id':event_id,'headline_analysis_ready':bool(usable),'supplementary_framing_ready':len({a.source_id for a in supplements})>=2,
        'full_article_analysis_ready':len({a.source_id for a in usable if a.evidence_scope=='A3'})>=2,
        'multi_source_framing_ready':len({a.source_id for a in usable})>=2,'factual_evidence_ready':factual_ready,'cross_verification_ready':cross,
        'neutral_brief_ready':cross and bool(extraction.fact_candidates or extraction.attributed_claims),
        'detailed_neutral_summary_ready':False,'framing_source_count':len({a.source_id for a in usable}),'framing_country_count':len({a.source_country for a in usable}),
        'usable_content_evidence_count':len(content),'confirmed_independent_origins':len(roots),
        'reason':'Headline/excerpt comparison readiness is separate from factual grounding. Detailed synthesis is not implemented or verified in Phase 06.'}
