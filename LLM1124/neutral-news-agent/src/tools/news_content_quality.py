"""Local, conservative API-content diagnostics; no LLM and no source-text retention."""
import re
from collections import Counter


def assess(title, content, description=None, provider=None):
    content=(content or '').strip();description=(description or '').strip()
    placeholder=bool(re.search(r'only available in|upgrade.*plan|access denied|enable javascript',content,re.I))
    # Providers use both [+123 chars] and [...123 chars] suffixes.
    trunc=bool(re.search(r'\[(?:\+|\.{3})?\s*\d+[\s\w]*?(?:chars|characters)\]|\.{3}$|…$',content,re.I))
    words=re.findall(r"\b[\w'-]+\b",content)
    sentences=[s.strip() for s in re.split(r'(?<=[.!?])\s+',content) if s.strip()]
    significant=set(re.findall(r'[a-z]{4,}',title.lower()))-{'says','said','news','after','with','from','that','this','over','amid'}
    overlap=sorted(significant&set(re.findall(r'[a-z]{4,}',content.lower())))
    menu=bool(re.search(r'accept all cookies|cookie settings|subscribe to our newsletter|sign up for our|advertisement\s+advertisement',content,re.I))
    actor=bool(re.search(r'\b(?:Israel|Iran|Hamas|Houthi|Houthis|Hezbollah|Saudi|military|army|minister|government|Palestinian|Israeli|Lebanese)\b',content,re.I))
    action=bool(re.search(r'\b(?:attack\w*|kill\w*|strik\w*|struck|bomb\w*|ceasefire|truce|deploy\w*|warn\w*|said|says|announce\w*|negotiat\w*|agreement|troops|missile\w*)\b',content,re.I))
    substance=bool(content and not placeholder and len(words)>=25 and actor and action and overlap and not menu)
    # Never promote an unverified non-truncated API body to Level 4.
    level=0 if not(content or description) or placeholder else 3 if substance and len(words)>=150 and trunc else 2 if substance else 1
    return {'content_received':bool(content and not placeholder),'description_present':bool(description),'description_word_count':len(description.split()),
        'character_count':len(content),'word_count':len(words),'sentence_count':len(sentences),'truncation_marker':trunc,
        'title_body_term_overlap':overlap,'title_body_semantic_match':'unverified','advert_menu_signals':menu,
        'duplicate_sentence_count':sum(n-1 for n in Counter(sentences).values() if n>1),
        'specific_actor_signal':actor,'action_signal':action,'attribution_signal':bool(re.search(r'[“\"]|\b(?:said|says|according to)\b',content)),
        'context_signal':bool(re.search(r'\b(?:since|following|after|because|earlier|agreement|war|conflict)\b',content,re.I)),
        'content_level':level,'content_quality_passed':substance,'quality_validation_scope':'local_rule_screen_not_semantic_entailment_or_human_gold',
        'full_article_verified':False,'completeness_status':'confirmed_truncated' if trunc else 'full_completeness_unverified',
        'content_equals_description':bool(content and content==description),'raw_text_persisted':False}
