"""Route explicit website requests without taking over explanatory questions."""
import re

_EXPLANATION = re.compile(
    r'(?:\b(?:why|explain|compare|summari[sz]e|mechanism|how (?:does|do|did|can.+affect)|'
    r'what(?:\s+\w+){0,4}\s+(?:means?|evidence|mechanisms?))\b|چرا|توضیح|مقایسه|erkläre|warum)',
    re.I,
)
_SITE = re.compile(r'\b(?:lab|labs|learning|courses?|workspace|lms|topics|forum|newsletter)\b', re.I)
_LOCATION = re.compile(r'^(?:where\b|can i (?:use|open|access|join)\b|is\b.+\bavailable\b)', re.I)


def public_intent(question, section, history):
    if re.search(r'\b(?:sources?|evidence|citations?|references?)\b|منابع|ارجاع|quellen', question, re.I):
        return 'evidence'
    if _EXPLANATION.search(question):
        return 'page_explanation' if section or re.search(r'\bthis (?:page|essay|section)\b', question, re.I) else 'science'
    if _SITE.search(question) and _LOCATION.search(question):
        return 'navigation'
    if history and re.search(r'\b(?:why|that|it|previous|more|continue|deeper)\b|بیشتر|genauer', question, re.I):
        return 'follow_up'
    return 'public'


def answer_tokens(intent):
    return {'science': 1150, 'page_explanation': 1000, 'evidence': 1000,
            'follow_up': 900, 'navigation': 320}.get(intent, 720)
