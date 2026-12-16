"""Public Pulsar tools. Pure, bounded operations with no account or write access."""
from math import isfinite
from uuid import uuid4
from .lab_commands import command_request
from .incline import Incline

PHENOMENA = {'inclined-plane': Incline()}


class LessonCommands:
    """Adapt a trusted built-in renderer to Pulsar's scoped command contract."""

    def __init__(self, model):
        types = {k: dict(type='number', min=lo, max=hi)
                 for k, (_, lo, hi, *_) in model.controls.items()}
        types['target'] = dict(type='string', enum=model.targets)
        args = {'set': {k: k for k in model.controls}, 'focus': {'target': 'target'}}
        self.manifest = dict(parameter_types=types, commands={
            name: dict(parameters=args.get(name, {}), confirmation=False, effect='session_visualization')
            for name in ('reset', 'set', 'focus', 'run', 'pause', 'compare')
        })


def number(value, lower, upper):
    if type(value) not in (int, float) or not isfinite(value) or not lower <= value <= upper:
        raise ValueError('outside simulation range')
    return value


def parameters(model, raw):
    if not isinstance(raw, dict) or raw.keys() != model.controls.keys():
        raise ValueError('unknown control')
    values = {k: number(raw[k], lo, hi) for k, (_, lo, hi, *_) in model.controls.items()}
    model.validate(values)
    return values


def execute(tool, slug, data):
    if not isinstance(slug, str) or slug not in PHENOMENA or not isinstance(data, dict):
        raise ValueError('unknown simulation')
    model = PHENOMENA[slug]
    values = parameters(model, data.get('settings', model.defaults))
    if tool == 'lab.plan':
        steps = []
        adapter = LessonCommands(model)
        scope = dict(lab_id=slug, session_id=uuid4().hex)
        revision = 0
        for target, focus, run, caption, compare in model.plan(values):
            commands = [('reset', None), ('set', parameters(model, target)), ('focus', focus)]
            if focus not in model.targets:
                raise ValueError('invalid focus')
            commands.append(('run' if run else 'pause', None))
            if compare:
                commands.append(('compare', None))
            batch = []
            for name, value in commands:
                arguments = {'target': value} if name == 'focus' else value or {}
                batch.append(command_request(adapter, scope, revision,
                                             dict(command=name, arguments=arguments),
                                             revision, scope['session_id']))
                revision += 1
            steps.append(dict(commands=batch, caption=caption))
        return dict(slug=slug, controls=model.controls, settings=values, steps=steps,
                    session=scope['session_id'], capabilities=list(adapter.manifest['commands']))
    if tool != 'lab.observe':
        raise ValueError('unsupported request')
    plan = execute('lab.plan', slug, {'settings': data['origin']})['steps']
    index = data['index']
    if type(index) is not int or not 0 <= index < len(plan) or data['focus'] not in model.targets:
        raise ValueError('invalid checkpoint')
    revision = sum(len(step['commands']) for step in plan[:index+1])
    if data.get('revision') != revision:
        raise ValueError('stale checkpoint')
    return dict(phenomenon=slug, settings=values, focus=data['focus'],
                revision=revision, running=data.get('running') is True,
                lesson_complete=data.get('completed') is True,
                exploring=data.get('exploring') is True, measurements=model.observe(values, data),
                completed=[s['caption'] for s in plan[:index]], current=plan[index]['caption'],
                next_goal=plan[index+1]['caption'] if index+1 < len(plan) else None,
                trials=[model.trial(parameters(model, p)) for p in data.get('trials', [])[-4:]])


def public_observation(data, key):
    if key != '/lab' or not isinstance(data.get('simulation'), dict):
        return None
    state = data['simulation']
    try:
        return execute('lab.observe', state['slug'], state)
    except (ValueError, KeyError, TypeError, OverflowError):
        return None
