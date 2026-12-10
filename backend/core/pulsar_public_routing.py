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
    if re.search(r'\b(?:in (?:great )?depth|comprehensive|deep dive|systematic comparison)\b', question, re.I):
        return 'deep'
    if re.search(r'^(?:what is|what are|define|who is)\b', question, re.I) and (
        len(question.split()) <= 12 and not section and not history
    ):
        return 'simple'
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
    return {'simple': 128, 'navigation': 128, 'public': 240, 'follow_up': 320,
            'page_explanation': 440, 'science': 540, 'evidence': 520, 'deep': 900}[intent]


def model_operation(intent):
    return {'simple': 'public_brief', 'navigation': 'public_brief', 'deep': 'deep'}.get(intent, 'answer')
