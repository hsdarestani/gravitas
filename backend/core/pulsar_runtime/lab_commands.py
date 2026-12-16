"""Session-scoped simulator command validation and acknowledgement contracts."""
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re

from .tools import ToolDefinition, ToolRegistry


@dataclass(frozen=True)
class LabCapability:
    manifest: dict
    validate_state: object
    observe_effect: object
    interpret: object


def source_root():
    return Path(__file__).resolve().parents[3] / 'lab-sources'


@lru_cache(maxsize=1)
def adapters():
    from core import brain_map_contract
    manifest = json.loads((source_root() / 'brain-map' / 'manifest.json').read_text())['capabilities']
    return {'brain-map': LabCapability(
        manifest, brain_map_contract.validate_state, brain_map_contract.observe_effect,
        brain_map_contract.interpret,
    )}


def active_adapter(lab):
    adapter = adapters().get(lab.slug)
    if not adapter or not lab.published_config.get('pulsar_enabled', True):
        return None
    if lab.published_config.get('command_manifest') != adapter.manifest['simulator_version']:
        return None
    return adapter


def typed_arguments(adapter, command, arguments):
    manifest = adapter.manifest
    definition = manifest['commands'].get(command) if isinstance(command, str) else None
    if not definition or not isinstance(arguments, dict) or set(arguments) != set(definition['parameters']):
        raise ValueError('unsupported_command_or_arguments')
    if definition['confirmation']:
        raise ValueError('confirmation_required')

    def validate(value, kind):
        schema = manifest['parameter_types'][kind]
        if schema['type'] == 'number':
            return type(value) in (float, int) and schema['min'] <= value <= schema['max']
        if schema['type'] == 'boolean':
            return type(value) is bool
        if schema['type'] == 'string':
            allowed = schema.get('enum', manifest.get(schema.get('enum_from'), ()))
            return isinstance(value, str) and value in allowed
        return (isinstance(value, list) and schema['min_items'] <= len(value) <= schema['max_items']
                and all(validate(item, schema['items']) for item in value)
                and len(set(value)) == len(value))

    if not all(validate(arguments[key], kind) for key, kind in definition['parameters'].items()):
        raise ValueError('invalid_arguments')
    registry = ToolRegistry(ToolDefinition(name, 'lab_controller', 'r0', 'read' if row['effect'] == 'read'
                                          else 'session_visualization', row['effect'])
                            for name, row in manifest['commands'].items())
    if command not in registry.allowed_names(skill_name='lab_controller', profile={}):
        raise ValueError('tool_out_of_scope')
    return arguments


def command_request(adapter, scope, revision, step, index, nonce):
    command = step['command']
    arguments = typed_arguments(adapter, command, step['arguments'])
    identity = hashlib.sha256(f'{nonce}:{index}'.encode()).hexdigest()[:32]
    return {'command_id': identity, 'lab_id': scope['lab_id'], 'session_id': scope['session_id'],
            'expected_state_revision': revision, 'command': command, 'arguments': arguments}


def check_receipt(adapter, envelope, reply):
    if not isinstance(reply, dict):
        raise ValueError('missing_receipt')
    for field in ('command_id', 'lab_id', 'session_id'):
        if reply.get(field) != envelope[field]:
            raise ValueError('receipt_scope_mismatch')
    status = reply.get('status')
    if status in ('rejected', 'failed', 'timed_out', 'unknown'):
        return status, None
    if status != 'succeeded':
        return 'unknown', None
    before = envelope['expected_state_revision']
    observation = adapter.validate_state(reply.get('observed_state'))
    read = adapter.manifest['commands'][envelope['command']]['effect'] == 'read'
    if (reply.get('previous_state_revision') != before
            or observation['revision'] != before + (0 if read else 1)
            or reply.get('state_revision') != observation['revision']
            or not adapter.observe_effect(envelope, observation)):
        raise ValueError('receipt_state_mismatch')
    return 'succeeded', observation


def valid_id(value):
    return isinstance(value, str) and bool(re.fullmatch(r'[a-f0-9]{32}', value))
