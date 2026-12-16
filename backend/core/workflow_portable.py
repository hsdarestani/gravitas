"""Validation for portable Workflow Studio definitions (not live execution state)."""
import json
import re
from django.core.exceptions import ValidationError
from .studio_canvas import validate_canvas

SCHEMA = 'graviquest.workflow/v1'
MAX_BYTES = 512_000


def document_fits(document):
    try:
        return len(json.dumps(document, ensure_ascii=False, separators=(',', ':')).encode('utf-8')) <= MAX_BYTES
    except (UnicodeError, RecursionError):
        return False


def validate_portable_workflow(snapshot):
    def require(condition):
        if not condition:
            raise ValidationError('invalid_workflow_document')

    def string(value, limit, required=False):
        return isinstance(value, str) and '\x00' not in value and len(value) <= limit and (not required or bool(value.strip()))

    def integer(value, low, high):
        return type(value) is int and low <= value <= high

    require(isinstance(snapshot, dict) and set(snapshot) == {
        'tasks', 'edges', 'groups', 'frames', 'layoutArrows', 'loops'
    })
    tasks = snapshot['tasks']
    require(isinstance(tasks, list) and 1 <= len(tasks) <= 120)
    ids = set()
    for task in tasks:
        require(isinstance(task, dict) and set(task) == {
            'id', 'title', 'description', 'icon', 'durationDays', 'dod', 'checklist',
            'importance', 'idea', 'x', 'y'
        })
        key = task['id']
        require(isinstance(key, str) and re.fullmatch(r'[A-Za-z0-9-]{1,80}', key) and key not in ids)
        ids.add(key)
        require(string(task['title'], 240, True) and string(task['description'], 12000)
                and task['icon'] == 'circle' and integer(task['importance'], 1, 10)
                and (task['durationDays'] is None or integer(task['durationDays'], 1, 3650))
                and type(task['idea']) is bool)
        for field, limit in [('dod', 12000), ('checklist', 500)]:
            entries = task[field]
            require(isinstance(entries, list) and len(entries) <= 100
                    and all(string(entry, limit) for entry in entries))
    edges = snapshot['edges']
    require(isinstance(edges, list) and len(edges) <= 1200)
    outgoing = {key: set() for key in ids}
    for edge in edges:
        require(isinstance(edge, list) and len(edge) == 2 and all(isinstance(key, str) and key in ids for key in edge))
        source, target = edge
        require(source != target and target not in outgoing[source])
        outgoing[source].add(target)

    def reaches(start, target):
        pending, seen = list(outgoing[start]), set()
        while pending:
            node = pending.pop()
            if node == target:
                return True
            if node not in seen:
                seen.add(node)
                pending.extend(outgoing[node])
        return False

    require(not any(reaches(key, key) for key in ids))
    canvas = {'positions': {task['id']: {'x':task['x'], 'y':task['y']} for task in tasks},
              'frames': snapshot['frames'], 'groups': snapshot['groups'],
              'arrows': snapshot['layoutArrows'], 'loops': snapshot['loops'], 'start_date': ''}
    try:
        validate_canvas(canvas, ids)
    except (TypeError, KeyError, ValueError, AttributeError):
        raise ValidationError('invalid_workflow_document') from None
    members = set()
    for group in snapshot['groups']:
        require(not members.intersection(group['members']))
        members.update(group['members'])
        require(not any(reaches(a, b) for a in group['members'] for b in group['members'] if a != b))
    loops = set()
    for loop in snapshot['loops']:
        pair = (loop['from'], loop['to'])
        require(loop['count'] == 0 and pair not in loops and
                (loop['from'] == loop['to'] or reaches(loop['to'], loop['from'])))
        loops.add(pair)
    return snapshot

def portable_ids(snapshot):
    """Use local aliases; canonical task identifiers must not escape the project."""
    from copy import deepcopy
    snapshot = deepcopy(snapshot)
    aliases = {task['id']: f'node-{i}' for i, task in enumerate(snapshot['tasks'], 1)}
    for task in snapshot['tasks']:
        task['id'] = aliases[task['id']]
    snapshot['edges'] = [[aliases[a], aliases[b]] for a, b in snapshot['edges']]
    for group in snapshot['groups']:
        group['members'] = [aliases[key] for key in group['members']]
    for arrow in snapshot['layoutArrows']:
        for key in ('from', 'to'):
            arrow[key] = aliases.get(arrow[key], arrow[key])
    for loop in snapshot['loops']:
        for key in ('from', 'to'):
            loop[key] = aliases[loop[key]]
    return snapshot
