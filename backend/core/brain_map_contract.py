"""Brain Map's educational state and deterministic explicit-intent subset."""
import re

REGIONS = ('frontal_lobe', 'parietal_lobe', 'temporal_lobe', 'occipital_lobe', 'cerebellum', 'brainstem')
VIEWS = ('lateral', 'visual_pathway')
STATE_FIELDS = {'revision', 'view', 'highlighted_regions', 'focused_region', 'previous_region',
                'show_labels', 'show_connections', 'pathway_step', 'playing'}
ACTION = re.compile(
    r'^(?:(?:please|bitte)\s+)?(?:show|highlight|focus|remove|clear|reset|pause|play|start|'
    r'next step|switch|hide|display|markiere|zeige|fokussiere|setze|entferne|pausiere|'
    r'نمایش|نشان|برجسته|پاک|حذف|بازنشانی|تمرکز|زوم|یک گام)\b|'
    r'^(?:لطفاً )?.{0,80}(?:نشان بده|برجسته کن|پاک کن|بازنشانی کن|نمایش بده|تمرکز کن)[؟.!]?$', re.I)
READ_ONLY = re.compile(r'^(?:what|why|compare|describe|explain|was|warum|vergleiche|erkläre)\b|'
                       r'^(?:چرا|چه|مقایسه|توضیح)|(?:چیست|چه کار می.کند|چه کاری دارد)[؟?]?$',
                       re.I)


def validate_state(value):
    if not isinstance(value, dict) or set(value) != STATE_FIELDS:
        raise ValueError('invalid_state')
    if (type(value['revision']) is not int or not 1 <= value['revision'] < 10**9
            or value['view'] not in VIEWS
            or any(value[key] not in (*REGIONS, '') for key in ('focused_region', 'previous_region'))
            or type(value['pathway_step']) is not int or not -1 <= value['pathway_step'] < 7
            or any(type(value[key]) is not bool for key in ('show_labels', 'show_connections', 'playing'))):
        raise ValueError('invalid_state')
    ids = value['highlighted_regions']
    if (not isinstance(ids, list) or len(ids) > len(REGIONS)
            or any(region not in REGIONS for region in ids) or len(set(ids)) != len(ids)):
        raise ValueError('invalid_state')
    return value


def observe_effect(envelope, state):
    command = envelope['command']
    args = envelope['arguments']
    if command in ('highlight_regions', 'highlight_region'):
        return (state['view'] == 'lateral'
                and state['highlighted_regions'] == args.get('region_ids', [args.get('region_id')]))
    if command == 'focus_region':
        return state['view'] == 'lateral' and state['focused_region'] == args['region_id']
    if command == 'clear_highlights':
        return state['highlighted_regions'] == [] and state['focused_region'] == ''
    if command in ('show_labels', 'show_connections'):
        return state[command] is args['enabled']
    if command == 'set_view':
        return state['view'] == args['view']
    if command == 'animate_pathway':
        return state['view'] == 'visual_pathway' and state['pathway_step'] >= 0 and state['playing'] == (args['mode'] == 'play')
    if command == 'pause_animation':
        return state['playing'] is False
    if command == 'reset_visualization':
        return (state['highlighted_regions'] == [] and state['focused_region'] == ''
                and state['previous_region'] == '' and state['view'] == 'lateral'
                and state['pathway_step'] == -1 and not state['playing']
                and state['show_labels'] and not state['show_connections'])
    return command in ('get_lab_capabilities', 'get_simulation_state')


def interpret(question, state, manifest):
    """Return whether mutations are allowed and an optional narrow offline action."""
    q = question.casefold().strip().replace('ي', 'ی').replace('ك', 'ک').replace('\u200c', ' ')
    if READ_ONLY.search(q) or not ACTION.search(q):
        return False, None
    plain = re.sub(r'[؟?!.,]+$', '', q).strip()
    exact = {
        'reset the brain map': ('reset_visualization', {}),
        'نقشه مغز را بازنشانی کن': ('reset_visualization', {}),
        'setze die gehirnkarte zurück': ('reset_visualization', {}),
        'remove the highlights': ('clear_highlights', {}),
        'برجسته سازی را پاک کن': ('clear_highlights', {}),
        'entferne die markierungen': ('clear_highlights', {}),
        'pause animation': ('pause_animation', {}),
        'pausiere die animation': ('pause_animation', {}),
        'show that process step by step': ('animate_pathway', {'mode': 'step'}),
        'آن فرایند را گام به گام نشان بده': ('animate_pathway', {'mode': 'step'}),
        'zeige den vorgang schritt für schritt': ('animate_pathway', {'mode': 'step'}),
        'show me how visual information reaches the visual cortex': ('animate_pathway', {'mode': 'play'}),
        'مسیر بینایی را نشان بده': ('animate_pathway', {'mode': 'play'}),
        'zeige den sehweg': ('animate_pathway', {'mode': 'play'}),
        'highlight the parts involved in visual processing':
            ('highlight_regions', {'region_ids': ['occipital_lobe', 'temporal_lobe', 'parietal_lobe']}),
    }
    if plain in exact:
        return True, exact[plain]
    previous = state['previous_region'] or state['focused_region']
    if previous and plain in ('focus on the previous region', 'auf die vorherige region fokussieren',
                               'روی ناحیه قبلی تمرکز کن'):
        return True, ('focus_region', {'region_id': previous})
    for key, row in manifest['regions'].items():
        variants = (f'show me the {row["label"].casefold()}', f'{row["fa"].replace(chr(8204), " ")} را نشان بده',
                    f'zeige das {row["de"].casefold()}', f'zeige den {row["de"].casefold()}')
        if plain in variants:
            return True, ('highlight_region', {'region_id': key})
    return True, None
