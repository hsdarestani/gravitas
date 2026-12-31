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


def v2_snapshot(document):
    """Compile the public schema into the existing template materializer's input."""
    from .studio_scheduling import schedule_date

    def check(value):
        if not value:
            raise ValidationError('invalid_workflow_document')

    def label(value, size=80):
        check(isinstance(value, str) and value.strip() and len(value) <= size)
        return value.strip()

    def entries(obj, key, limit=120):
        value = obj.get(key, [])
        check(isinstance(value, list) and len(value) <= limit)
        return value

    check(isinstance(document, dict) and document.get('schema') == 'graviquest.workflow/v2' and document_fits(document))
    label(document['name'], 120)
    check(document.get('deadlineMode', 'optional') in ('none', 'optional'))
    schedule_date(document.get('deadline'))
    flow = document['workflow']
    tasks = entries(flow, 'tasks')
    ids = {label(t['id'], 64) for t in tasks}
    check(ids and len(ids) == len(tasks) and all(re.fullmatch('[a-z0-9][a-z0-9-]*', i) for i in ids))
    parents, ancestors, levels = {}, {}, {}
    for task in tasks:
        after = entries(task, 'after')
        check(set(after) <= ids and len(set(after)) == len(after))
        parents[task['id']] = after

    def visit(key, path):
        check(key not in path)
        if key not in ancestors:
            sources = parents[key]
            ancestors[key] = set(sources).union(*(visit(s, path | {key}) for s in sources))
            levels[key] = max((levels[s]+1 for s in sources), default=0)
        return ancestors[key]

    for key in ids:
        visit(key, set())
    snapshot = {'tasks': [], 'edges': [[s,t] for t in parents for s in parents[t]], 'groups': [],
                'frames': [], 'loops': [], 'labels': [], 'mode': document.get('deadlineMode', 'optional'),
                'deadline': document.get('deadline') or ''}
    named = set()
    for edge in entries(flow, 'arrowNames', 800):
        pair = edge['from'], edge['to']
        check(pair not in named and pair[0] in parents[pair[1]])
        named.add(pair)
        snapshot['labels'].append([*pair, label(edge['name'], 60)])
    sections, grouped = {}, set()
    top = 40
    positions = {}
    for index, section in enumerate(entries(flow, 'sections')):
        members = entries(section, 'tasks')
        check(len(set(members)) == len(members) and set(members) <= ids - sections.keys())
        sections.update(dict.fromkeys(members, index))
        size = max(1,len(members))*180+80
        snapshot['frames'].append(dict(id=f'section-{index}', title=label(section['title']),
            x=40, y=top, width=260*(1+max((levels[m] for m in members), default=0)), height=size))
        for i,m in enumerate(members):
            positions[m] = top+130+180*i
        top += size+60
    for i, group in enumerate(entries(flow, 'parallel')):
        members = entries(group, 'tasks', 100)
        check(len(members)>=2 and len(set(members))==len(members) and set(members) <= ids-grouped)
        check(len({sections.get(m) for m in members}) == 1 and not any(ancestors[m].intersection(members) for m in members))
        grouped.update(members)
        snapshot['groups'].append(dict(id=f'parallel-{i}',title=label(group['title']),members=members))
    seen = set()
    for i, loop in enumerate(entries(flow,'reviewLoops')):
        a,b = loop['from'],loop['to']
        check(a in ids and (a==b or b in ancestors[a]) and (a,b) not in seen)
        check(type(loop['passes']) is int and 1 <= loop['passes'] <= 100 and type(loop.get('optional',False)) is bool)
        seen.add((a,b))
        snapshot['loops'].append({'from':a,'to':b,'id':f'loop-{i}','target':loop['passes'],
                                  'optional':loop.get('optional',False),'count':0})
        if 'name' in loop:
            snapshot.setdefault('loop_labels',{})[f'loop:loop-{i}'] = label(loop['name'],60)
    lanes = {}
    for task in tasks:
        key = task['id']
        start,due = schedule_date(task.get('start')),schedule_date(task.get('due'))
        check(not start or not due or start <= due)
        description = task.get('description','')
        check(isinstance(description,str) and len(description)<=6000)
        level = levels[key]
        y = positions.get(key, top+100+lanes.get(level,0)*180)
        lanes[level] = lanes.get(level,0)+1
        snapshot['tasks'].append(dict(id=key, title=label(task['title']), description=description,
            dod=[label(v,160) for v in entries(task,'definitionOfDone',40)],
            checklist=[label(v,160) for v in entries(task,'checklist',40)],
            x=160+260*level,y=y, start=task.get('start'), due=due))
    return snapshot


def v2_document(project, rows, snapshot, canvas):
    def stable_id(task, index):
        value = (task.source_metadata or {}).get('studio_workflow_id') if isinstance(task.source_metadata, dict) else None
        return value if isinstance(value, str) and re.fullmatch(r'[a-z0-9][a-z0-9-]{0,63}', value) else f'step-{task.pk}'
    by_id = {str(t.pk): stable_id(t, i) for i,t in enumerate(rows,1)}
    labels = canvas.get('arrow_labels',{})
    flow = {'tasks': [], 'sections': [], 'parallel': [], 'arrowNames': [], 'reviewLoops': []}
    for item,row in zip(snapshot['tasks'],rows):
        pk = item['id']
        after = [a for a,b in snapshot['edges'] if b==pk]
        step = dict(id=by_id[pk],title=row.title,description=row.description,checklist=item['checklist'],
                    definitionOfDone=row.definition_of_done.splitlines() if row.definition_of_done else [],
                    after=[by_id[a] for a in after])
        if row.due_date:
            step['due'] = row.due_date.isoformat()
        start = row.source_metadata.get('studio_schedule',{}).get('start_date')
        if start:
            step['start'] = start
        flow['tasks'].append(step)
        for a in after:
            if name := labels.get(f'dependency:{a}/{pk}'):
                flow['arrowNames'].append({'from':by_id[a], 'to':by_id[pk], 'name':name})
    assigned = set()
    for frame in snapshot['frames']:
        members = [by_id[k] for k,p in canvas.get('positions',{}).items() if k in by_id and k not in assigned
                   and frame['x'] <= p['x'] <= frame['x']+frame['width']
                   and frame['y'] <= p['y'] <= frame['y']+frame['height']]
        assigned.update(k for k in by_id if by_id[k] in members)
        flow['sections'].append(dict(title=frame['title'], tasks=members))
    for group in snapshot['groups']:
        flow['parallel'].append(dict(title=group['title'],tasks=[by_id[k] for k in group['members']]))
    for loop in snapshot['loops']:
        out = {'from':by_id[loop['from']], 'to':by_id[loop['to']], 'passes':loop['target'],'optional':loop['optional']}
        if name := labels.get('loop:'+loop['id']):
            out['name'] = name
        flow['reviewLoops'].append(out)
    document = {'schema':'graviquest.workflow/v2','name':project.title,'description':project.description,
                'deadlineMode':canvas.get('deadline_mode','optional'),'workflow':flow}
    if canvas.get('deadline') and document['deadlineMode']!='none':
        document['deadline']=canvas['deadline']
    v2_snapshot(document)
    return document
