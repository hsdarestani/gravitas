from time import monotonic

from .continuity import begin_run, build_continuity_prefix, complete_run, fail_run
from .decisions import DecisionRouter
from .profiles import assert_skill_allowed, snapshot
from .production_provider import public_model_gateway
from .providers import ModelGateway
from .skills import SkillRegistry
from .tools import ToolRegistry
from .trace import emit
from .observation import current, observe_harness
from .types import HarnessResult, InvocationContext


class PulsarHarness:
    """Shared runtime for every Pulsar surface.

    User memory/profile narrows capabilities. Live object ACLs are still
    enforced in the context/tool services before any data is read or written.
    """

    def __init__(self, *, skills=None, tools=None, decisions=None, models=None):
        self.skills = skills or SkillRegistry()
        self.tools = tools or ToolRegistry()
        self.decisions = decisions or DecisionRouter()
        self.models = models or ModelGateway()

    def models_for_surface(self, surface):
        return public_model_gateway() if surface == 'public_v11' else self.models

    def configured(self, surface=None):
        return self.models_for_surface(surface).configured()

    @observe_harness
    def run_text(
        self,
        *,
        system,
        user,
        max_tokens=900,
        temperature=0.2,
        surface='unknown',
        skill=None,
        operation='chat',
        thread_id=None,
        user_id=None,
        workspace_id=None,
        locale=None,
        metadata=None,
        actor=None,
    ):
        invocation = InvocationContext.create(
            surface=surface,
            thread_id=thread_id,
            user_id=user_id or (getattr(actor, 'pk', None) if actor else None),
            workspace_id=workspace_id,
            locale=locale,
            metadata=metadata,
        )
        trace = current.get()
        assembly_started = monotonic() if trace else None
        if trace:
            trace.row['run_id'] = invocation.run_id
        skill_def = self.skills.resolve(name=skill, surface=invocation.surface)
        if skill_def.requires_auth:
            assert_skill_allowed(actor, skill_def.name)
        profile = snapshot(actor)
        effective_thread_id = thread_id
        if (
            not effective_thread_id
            and actor is not None
            and getattr(actor, 'is_authenticated', False)
        ):
            effective_thread_id = 'primary'
        run = None
        continuity_prefix = ''
        run_metadata = dict(metadata or {})
        persist_continuity = run_metadata.get('continuity', True) is not False
        if operation in {
            'decision', 'date', 'risk', 'route', 'routing', 'approval',
            'done_check', 'classify', 'extract',
        }:
            persist_continuity = False
        if effective_thread_id and persist_continuity:
            if workspace_id not in (None, ''):
                run_metadata.setdefault('workspace_id', workspace_id)
            turn_input = str(run_metadata.get('turn_input') or user)
            _, run, history, memories = begin_run(
                actor,
                run_id=invocation.run_id,
                thread_key=effective_thread_id,
                surface=invocation.surface,
                skill=skill_def.name,
                input_text=turn_input,
                metadata=run_metadata,
            )
            continuity_prefix = build_continuity_prefix(history, memories)
            if trace:
                trace.private('selected_history', history)
                trace.private('memory_and_continuity_prefix', continuity_prefix)
                trace.step('selection', history_included=bool(history), memory_entries=len(memories),
                           source='authenticated_continuity')
        if trace:
            trace.step('assembly', started=assembly_started, operation=operation,
                       skill=skill_def.name, continuity_included=bool(continuity_prefix))

        allowed_tools = self.tools.allowed_names(
            skill_name=skill_def.name,
            profile=profile,
        )
        emit(
            'run.started',
            invocation,
            skill=skill_def.name,
            operation=operation,
            profile_version=profile.get('version'),
            allowed_tools=list(allowed_tools),
        )

        routing_started = monotonic() if trace else None
        selection = self.decisions.select_model(
            skill=skill_def,
            operation=operation,
            surface=invocation.surface,
        )
        if trace:
            trace.step('routing', started=routing_started, tier=selection.tier, decision_source=selection.decision_source,
                       reason=selection.reason, run_id=invocation.run_id)
        emit(
            'decision.model_tier',
            invocation,
            skill=skill_def.name,
            model_tier=selection.tier,
            reason=selection.reason,
            decision_source=selection.decision_source,
            decision_model=selection.decision_model,
        )

        try:
            effective_user = (
                continuity_prefix + '\n\nCurrent turn:\n' + str(user)
                if continuity_prefix
                else user
            )
            # Only the internal Forum moderation route requests structured
            # output. All other Pulsar surfaces keep their existing contract.
            model_options = {}
            if invocation.surface == 'forum_moderation' and operation == 'moderation':
                model_options['response_format'] = {
                    'type': 'json_schema',
                    'json_schema': {
                        'type': 'object',
                        'properties': {
                            'decision': {
                                'type': 'string',
                                'enum': ['approve', 'review', 'reject'],
                            },
                            'reason': {
                                'type': 'string',
                                'enum': [
                                    'ordinary_discussion', 'policy_uncertainty',
                                    'targeted_threat', 'credential_solicitation',
                                    'unsolicited_bulk_advertising',
                                ],
                            },
                            'confidence': {
                                'type': 'integer',
                                'minimum': 0, 'maximum': 100,
                            },
                            'evidence': {'type': 'string', 'maxLength': 200},
                        },
                        'required': ['decision', 'reason', 'confidence', 'evidence'],
                        'additionalProperties': False,
                    },
                }
            response = self.models_for_surface(invocation.surface).complete(
                system=system,
                user=effective_user,
                max_tokens=max_tokens,
                temperature=temperature,
                tier=selection.tier,
                **model_options,
            )
        except Exception as exc:
            fail_run(run, exc)
            emit(
                'run.failed',
                invocation,
                skill=skill_def.name,
                model_tier=selection.tier,
                error=exc.__class__.__name__,
            )
            raise

        if trace:
            trace.row.update(provider=response.provider, model=response.model,
                             provider_ms=(trace.row.get('provider_ms') or 0) + response.latency_ms)
            for key, value in (('input_tokens', response.input_tokens), ('output_tokens', response.output_tokens),
                               ('estimated_cost', response.estimated_cost_usd)):
                if value is not None and value > 0:
                    trace.row[key] = (trace.row.get(key) or 0) + value
            trace.step('inference', status='completed', provider=response.provider, model=response.model,
                       run_id=invocation.run_id, duration_ms=response.latency_ms,
                       input_tokens=response.input_tokens or None, output_tokens=response.output_tokens or None)
            trace.private('provider_response', response.text)
        complete_run(
            run,
            output_text=response.text,
            provider=response.provider,
            model=response.model,
            metadata={
                'model_tier': selection.tier,
                'decision_source': selection.decision_source,
                'latency_ms': response.latency_ms,
                'input_tokens': response.input_tokens,
                'output_tokens': response.output_tokens,
                'estimated_cost_usd': response.estimated_cost_usd,
            },
        )
        emit(
            'run.completed',
            invocation,
            skill=skill_def.name,
            model_tier=selection.tier,
            provider=response.provider,
            model=response.model,
            latency_ms=response.latency_ms,
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
            estimated_cost_usd=response.estimated_cost_usd,
        )
        return HarnessResult(
            text=response.text,
            provider=response.provider,
            model=response.model,
            model_tier=selection.tier,
            skill=skill_def.name,
            run_id=invocation.run_id,
            decision_source=selection.decision_source,
            tools=allowed_tools,
            profile_version=int(profile.get('version') or 0),
            latency_ms=response.latency_ms,
            input_tokens=response.input_tokens,
            output_tokens=response.output_tokens,
            estimated_cost_usd=response.estimated_cost_usd,
        )
