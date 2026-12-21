from django.conf import settings
from django.db import models, transaction
from django.db.models import Q
from django.utils import timezone
from django.core.exceptions import ValidationError


class Health(models.TextChoices):
    GREEN = 'green', 'Green'
    YELLOW = 'yellow', 'Yellow'
    RED = 'red', 'Red'


class WorkStatus(models.TextChoices):
    DRAFT = 'draft', 'Draft'
    ACTIVE = 'active', 'Active'
    READY = 'ready', 'Ready'
    WAITING = 'waiting', 'Waiting on owner'
    REVIEW = 'needs_review', 'Needs review'
    RETEST = 'retest', 'Acceptance retest'
    BLOCKED = 'blocked', 'Blocked'
    DONE = 'done', 'Done'
    ARCHIVED = 'archived', 'Archived'


class WorkflowState(models.TextChoices):
    NONE = '', 'No workflow'
    PENDING = 'pending', 'Approval pending'
    APPROVED = 'approved', 'Approved'


class WorkflowTaskError(ValidationError):
    """A task transition reserved for the workflow."""


class Priority(models.TextChoices):
    P0 = 'p0', 'P0 · Critical'
    P1 = 'p1', 'P1 · High'
    P2 = 'p2', 'P2 · Normal'
    P3 = 'p3', 'P3 · Low'


class OperatingProcess(models.Model):
    class Key(models.TextChoices):
        CONTENT = 'content', 'Media & Content'
        RESEARCH = 'research', 'Scientific Research'
        COMMERCIAL = 'commercial', 'Commercial Scientific Projects'
        TECHNOLOGY = 'technology', 'Technology & Infrastructure'
        OPERATIONS = 'operations', 'Operations / Management'

    workspace = models.ForeignKey('core.Workspace', on_delete=models.CASCADE, related_name='operating_processes')
    key = models.CharField(max_length=24, choices=Key.choices)
    name = models.CharField(max_length=180)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, related_name='gravitas_processes_owned', blank=True, null=True)
    flow = models.JSONField(default=list, blank=True)
    cadence = models.JSONField(default=list, blank=True)
    kpis = models.JSONField(default=list, blank=True)
    studio_task_presets = models.JSONField(default=list, blank=True)
    active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['id']
        constraints = [models.UniqueConstraint(fields=['workspace', 'key'], name='unique_operating_process_key')]


class StrategicObjective(models.Model):
    workspace = models.ForeignKey('core.Workspace', on_delete=models.CASCADE, related_name='strategic_objectives')
    code = models.CharField(max_length=32, blank=True, default='', db_default='')
    title = models.CharField(max_length=240)
    description = models.TextField(blank=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='gravitas_objectives_owned')
    quarter = models.CharField(max_length=32, blank=True)
    source_locked = models.BooleanField(default=False)
    sort_order = models.PositiveIntegerField(default=0, db_index=True)
    start_date = models.DateField(blank=True, null=True)
    due_date = models.DateField(blank=True, null=True)
    health = models.CharField(max_length=12, choices=Health.choices, default=Health.GREEN)
    status = models.CharField(max_length=16, choices=WorkStatus.choices, default=WorkStatus.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']
        constraints = [models.UniqueConstraint(fields=('workspace', 'code'), condition=~Q(code=''),
                                               name='okr_unique_objective_code')]


class KeyResult(models.Model):
    objective = models.ForeignKey(StrategicObjective, on_delete=models.CASCADE, related_name='key_results')
    code = models.CharField(max_length=32, blank=True, default='', db_default='')
    title = models.CharField(max_length=240)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True, related_name='gravitas_key_results_owned')
    description = models.TextField(blank=True, default='', db_default='')
    target_text = models.TextField(blank=True, default='', db_default='')
    priority = models.TextField(blank=True, default='', db_default='')
    metric_name = models.CharField(max_length=120, blank=True)
    source_locked = models.BooleanField(default=False)
    sort_order = models.PositiveIntegerField(default=0, db_index=True)
    unit = models.CharField(max_length=32, blank=True)
    baseline_value = models.DecimalField(max_digits=16, decimal_places=4, blank=True, null=True)
    target_value = models.DecimalField(max_digits=16, decimal_places=4, blank=True, null=True)
    current_value = models.DecimalField(max_digits=16, decimal_places=4, blank=True, null=True)
    confidence = models.PositiveSmallIntegerField(default=100)
    due_date = models.DateField(blank=True, null=True)
    health = models.CharField(max_length=12, choices=Health.choices, default=Health.GREEN)
    status = models.CharField(max_length=16, choices=WorkStatus.choices, default=WorkStatus.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['objective_id', 'id']
        constraints = [models.UniqueConstraint(fields=('objective', 'code'), condition=~Q(code=''),
                                               name='okr_unique_result_code')]


class KeyResultMilestone(models.Model):
    progress_percent = models.PositiveSmallIntegerField(null=True)
    result = models.ForeignKey(KeyResult, on_delete=models.CASCADE, related_name='monthly_milestones')
    month = models.PositiveSmallIntegerField()
    title = models.TextField()
    due_date = models.DateField(blank=True, null=True)
    completed = models.BooleanField(default=False)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['sort_order', 'pk']
        constraints = [
            models.CheckConstraint(condition=Q(month__gte=1, month__lte=6), name='okr_milestone_month_in_cycle'),
        ]


class Initiative(models.Model):
    workspace = models.ForeignKey('core.Workspace', on_delete=models.CASCADE, related_name='initiatives')
    key_result = models.ForeignKey(KeyResult, on_delete=models.CASCADE, related_name='initiatives')
    process = models.ForeignKey(OperatingProcess, on_delete=models.PROTECT, related_name='initiatives')
    title = models.CharField(max_length=240)
    description = models.TextField(blank=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='gravitas_initiatives_owned')
    priority = models.CharField(max_length=8, choices=Priority.choices, default=Priority.P2)
    stage = models.CharField(max_length=80, blank=True)
    health = models.CharField(max_length=12, choices=Health.choices, default=Health.GREEN)
    status = models.CharField(max_length=16, choices=WorkStatus.choices, default=WorkStatus.ACTIVE)
    start_date = models.DateField(blank=True, null=True)
    due_date = models.DateField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['priority', '-updated_at']


class OperatingCycle(models.Model):
    class Cadence(models.TextChoices):
        WEEKLY = 'weekly', 'Weekly'
        BIWEEKLY = 'biweekly', 'Biweekly'
        MONTHLY = 'monthly', 'Monthly'
        QUARTERLY = 'quarterly', 'Quarterly'
        AD_HOC = 'ad_hoc', 'Ad hoc'

    workspace = models.ForeignKey('core.Workspace', on_delete=models.CASCADE, related_name='operating_cycles')
    process = models.ForeignKey(OperatingProcess, on_delete=models.PROTECT, related_name='cycles')
    name = models.CharField(max_length=180)
    cadence = models.CharField(max_length=16, choices=Cadence.choices)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='gravitas_cycles_owned')
    start_date = models.DateField()
    end_date = models.DateField()
    status = models.CharField(max_length=16, choices=WorkStatus.choices, default=WorkStatus.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-start_date']


class OperatingMilestone(models.Model):
    workspace = models.ForeignKey('core.Workspace', on_delete=models.CASCADE, related_name='operating_milestones')
    initiative = models.ForeignKey(Initiative, on_delete=models.CASCADE, related_name='milestones')
    cycle = models.ForeignKey(OperatingCycle, on_delete=models.SET_NULL, related_name='milestones', blank=True, null=True)
    project = models.ForeignKey('core.ResearchProject', on_delete=models.SET_NULL, related_name='operating_milestones', blank=True, null=True)
    title = models.CharField(max_length=220)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='gravitas_milestones_owned')
    due_date = models.DateField(blank=True, null=True)
    definition_of_done = models.TextField(blank=True)
    health = models.CharField(max_length=12, choices=Health.choices, default=Health.GREEN)
    status = models.CharField(max_length=16, choices=WorkStatus.choices, default=WorkStatus.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    studio_linked_tasks = models.ManyToManyField('OperatingTask', blank=True, related_name='studio_linked_milestones')

    @transaction.atomic
    def save(self, *args, **kwargs):
        previous = type(self).objects.filter(pk=self.pk).values('title', 'due_date', 'status', 'owner_id').first() if self.pk else None
        result = super().save(*args, **kwargs)
        from .execution_history import _context, scalar
        from .layer_models import ActivityEvent
        fields = ('title', 'due_date', 'status', 'owner_id')
        changes = {key: {'from': scalar(previous[key]) if previous else None, 'to': scalar(getattr(self, key))}
                   for key in fields if previous is None or previous[key] != getattr(self, key)}
        if changes:
            actor, source = _context.get()
            ActivityEvent.objects.create(layer='core', action='milestone.lifecycle', actor_id=actor,
                object_type='operating_milestone', object_id=str(self.pk), detail={
                    'workspace_id': self.workspace_id, 'changes': changes, 'source': source})
        return result

    class Meta:
        ordering = ['due_date', 'id']


class OperatingWorkPackage(models.Model):
    """Commercial-project execution level explicitly defined by the Operating Model."""
    workspace = models.ForeignKey('core.Workspace', on_delete=models.CASCADE, related_name='operating_work_packages')
    milestone = models.ForeignKey(OperatingMilestone, on_delete=models.CASCADE, related_name='work_packages')
    project = models.ForeignKey('core.ResearchProject', on_delete=models.SET_NULL, related_name='operating_work_packages', blank=True, null=True)
    title = models.CharField(max_length=220)
    description = models.TextField(blank=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='gravitas_work_packages_owned')
    due_date = models.DateField(blank=True, null=True)
    definition_of_done = models.TextField(blank=True)
    status = models.CharField(max_length=16, choices=WorkStatus.choices, default=WorkStatus.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['due_date', 'id']


class OperatingMeeting(models.Model):
    class Kind(models.TextChoices):
        WEEKLY = 'weekly_gravitas', 'GraviQuest Weekly'
        EDITORIAL = 'content_editorial', 'Content Editorial'
        ACTIVE_PROJECT = 'active_project_review', 'Active Project Review'
        SCIENTIFIC = 'scientific_review', 'Scientific Review'
        TECH = 'tech_sprint', 'Tech Sprint Planning / Review'
        MONTHLY = 'monthly_operating_review', 'Monthly Operating Review'
        OKR_PLANNING = 'okr_planning', 'Strategy & OKR Planning'
        OKR_REVIEW = 'okr_review', 'OKR Review & Retrospective'
        CLIENT = 'client_project_review', 'Client / Project Review'

    workspace = models.ForeignKey('core.Workspace', on_delete=models.CASCADE, related_name='operating_meetings')
    process = models.ForeignKey(OperatingProcess, on_delete=models.SET_NULL, related_name='meetings', blank=True, null=True)
    kind = models.CharField(max_length=36, choices=Kind.choices)
    title = models.CharField(max_length=220)
    scheduled_for = models.DateTimeField()
    duration_minutes = models.PositiveIntegerField(default=60)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='gravitas_meetings_owned')
    decisions = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    status = models.CharField(max_length=16, choices=WorkStatus.choices, default=WorkStatus.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['scheduled_for']


class OperatingRisk(models.Model):
    """Minimal risk register for the Operations / Management control loop."""
    workspace = models.ForeignKey('core.Workspace', on_delete=models.CASCADE, related_name='operating_risks')
    initiative = models.ForeignKey(Initiative, on_delete=models.SET_NULL, related_name='risks', blank=True, null=True)
    project = models.ForeignKey('core.ResearchProject', on_delete=models.SET_NULL, related_name='operating_risks', blank=True, null=True)
    title = models.CharField(max_length=220)
    description = models.TextField(blank=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='gravitas_risks_owned')
    mitigation = models.TextField(blank=True)
    due_date = models.DateField(blank=True, null=True)
    health = models.CharField(max_length=12, choices=Health.choices, default=Health.YELLOW)
    status = models.CharField(max_length=16, choices=WorkStatus.choices, default=WorkStatus.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['health', 'due_date', '-updated_at']


class OperatingTask(models.Model):
    workspace = models.ForeignKey('core.Workspace', on_delete=models.CASCADE, related_name='operating_tasks')
    initiative = models.ForeignKey(Initiative, on_delete=models.SET_NULL, related_name='tasks', blank=True, null=True)
    milestone = models.ForeignKey(OperatingMilestone, on_delete=models.SET_NULL, related_name='tasks', blank=True, null=True)
    work_package = models.ForeignKey(OperatingWorkPackage, on_delete=models.SET_NULL, related_name='tasks', blank=True, null=True)
    cycle = models.ForeignKey(OperatingCycle, on_delete=models.SET_NULL, related_name='tasks', blank=True, null=True)
    project = models.ForeignKey('core.ResearchProject', on_delete=models.SET_NULL, related_name='operating_tasks', blank=True, null=True)
    meeting = models.ForeignKey(OperatingMeeting, on_delete=models.SET_NULL, related_name='action_items', blank=True, null=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name='gravitas_tasks_owned')
    title = models.CharField(max_length=240)
    description = models.TextField(blank=True)
    priority = models.CharField(max_length=8, choices=Priority.choices, default=Priority.P2)
    status = models.CharField(max_length=16, choices=WorkStatus.choices, default=WorkStatus.ACTIVE)
    due_date = models.DateField(blank=True, null=True)
    definition_of_done = models.TextField()
    studio_contributors = models.ManyToManyField(settings.AUTH_USER_MODEL, blank=True, related_name='studio_contributions')
    studio_duration_days = models.PositiveSmallIntegerField(blank=True, null=True)
    studio_labels = models.JSONField(default=list, blank=True, db_default=models.Value([], output_field=models.JSONField()))
    dependency = models.ForeignKey('self', on_delete=models.SET_NULL, related_name='dependants', blank=True, null=True)
    parent = models.ForeignKey('self', on_delete=models.PROTECT, related_name='subtasks', blank=True, null=True)
    workflow_state = models.CharField(max_length=8, choices=WorkflowState.choices, default='', editable=False)
    workflow_position = models.PositiveSmallIntegerField(null=True, editable=False)
    source_key = models.CharField(max_length=240, unique=True, null=True, blank=True)
    source_metadata = models.JSONField(default=dict, blank=True)
    blocked_reason = models.TextField(blank=True)
    execution_weight = models.PositiveIntegerField(blank=True, null=True)
    started_at = models.DateTimeField(blank=True, null=True)
    completed_at = models.DateTimeField(blank=True, null=True)
    date_provenance = models.JSONField(default=dict, blank=True)
    board_order = models.PositiveIntegerField(default=0, db_index=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)

    def clean(self):
        super().clean()
        if self.workflow_state == WorkflowState.PENDING and (self.status == WorkStatus.DONE or self.completed_at):
            raise WorkflowTaskError('Approve the required QA parts and use Final approval.', code='workflow_approval_required')
        if self.workflow_state == WorkflowState.APPROVED and self.status not in (WorkStatus.DONE, WorkStatus.ARCHIVED):
            raise WorkflowTaskError('This workflow has final approval.', code='workflow_already_approved')
        if self.workflow_position is not None and self.status == WorkStatus.ARCHIVED:
            raise WorkflowTaskError('Archive the parent task to stop its workflow.', code='workflow_step_locked')
        if not isinstance(self.source_metadata, dict):
            raise ValidationError({'source_metadata': 'Source metadata must be an object.'})
        seen = {self.pk} if self.pk else set()
        cursor = self.parent
        while cursor is not None:
            if cursor.pk in seen:
                raise ValidationError({'parent': 'A task hierarchy cannot contain a cycle.'})
            seen.add(cursor.pk)
            if cursor.workspace_id != self.workspace_id or cursor.project_id != self.project_id:
                raise ValidationError({'parent': 'Parent and child must share workspace and project.'})
            cursor = cursor.parent
        if self.pk and self.subtasks.exclude(workspace_id=self.workspace_id, project_id=self.project_id).exists():
            raise ValidationError({'project': 'Move the complete task family together.'})
        if self.dependency_id:
            from .task_dependencies import active_edges, validate_dependency_graph
            additional = active_edges(self.workspace_id).filter(task_id=self.pk).values_list('predecessor_id', flat=True) if self.pk else ()
            validate_dependency_graph(self.workspace_id, {
                self.pk: {self.dependency_id, *additional},
            })

    @transaction.atomic
    def save(self, *args, **kwargs):
        workflow_approval = kwargs.pop('workflow_approval', False)
        previous = None
        if self.pk:
            from .execution_history import TRACKED
            rows = type(self).objects.using(kwargs.get('using') or self._state.db).filter(pk=self.pk)
            if self.workflow_state or self.workflow_position is not None:
                rows = rows.select_for_update()
            previous = rows.values('source_key', 'workflow_state', 'workflow_position', *TRACKED).first()
            if previous and previous['source_key'] and previous['source_key'] != self.source_key:
                raise ValidationError({'source_key': 'A source binding is immutable.'})
            if previous:
                # The gate is changed by the workflow transaction alone.
                if not workflow_approval:
                    self.workflow_state = previous['workflow_state']
                if self.workflow_position != previous['workflow_position'] or (
                    self.workflow_position is not None and (
                        self.parent_id != previous['parent_id']
                        or (previous['status'] == WorkStatus.DONE and self.status != WorkStatus.DONE)
                    )
                ):
                    raise WorkflowTaskError('Use the parent workflow to manage this step.', code='workflow_step_locked')
        fields_to_write = kwargs.get('update_fields')
        entering_work = (previous and previous['status'] != self.status and self.status in (WorkStatus.ACTIVE, WorkStatus.DONE)
                         and (fields_to_write is None or 'status' in fields_to_write))
        new_dependency = self.dependency_id and (previous is None or previous['dependency_id'] != self.dependency_id)
        if new_dependency or entering_work:
            # A transition and an edge edit must observe the same canonical graph.
            from .models import Workspace
            Workspace.objects.select_for_update().get(pk=self.workspace_id)
        if entering_work and self.additional_predecessors.exists():
            from .task_dependencies import active_edges
            if (active_edges(self.workspace_id).filter(task_id=self.pk).exclude(predecessor__status=WorkStatus.DONE).exists()
                    or self.dependency_id and self.dependency.status != WorkStatus.DONE):
                raise WorkflowTaskError('Finish the prerequisites first.', code='task_prerequisites_incomplete')
        self.clean()
        from .task_dates import track_dates
        fields = track_dates(self, previous, kwargs.get('update_fields'))
        if kwargs.get('update_fields') is not None:
            kwargs['update_fields'] = set(kwargs['update_fields']) | fields
        result = super().save(*args, **kwargs)
        from .execution_history import record_task_save
        record_task_save(self, previous, kwargs.get('update_fields'), kwargs.get('using') or self._state.db)
        self._explicit_date_fields = set()
        return result

    class Meta:
        ordering = ['priority', 'due_date', '-updated_at']
        indexes = [
            models.Index(fields=['workspace', 'status', 'priority'], name='grav_task_status_priority'),
            models.Index(fields=['workspace', 'owner', 'status'], name='grav_task_owner_status'),
        ]
        constraints = [
            models.CheckConstraint(
                # Child tasks inherit a parent's KR and may remain unscheduled.
                # Keep the due-date rule for standalone initiative work.
                condition=(Q(initiative__isnull=True) | Q(cycle__isnull=False)
                           | Q(due_date__isnull=False) | Q(source_key__isnull=False)
                           | Q(parent__isnull=False)),
                name='grav_task_cycle_or_due',
            ),
            models.CheckConstraint(
                condition=Q(meeting__isnull=True) | Q(due_date__isnull=False),
                name='grav_meeting_action_due',
            ),
            models.CheckConstraint(
                condition=(Q(workflow_state=WorkflowState.NONE)
                           | (Q(workflow_state=WorkflowState.PENDING, completed_at__isnull=True) & ~Q(status=WorkStatus.DONE))
                           | Q(workflow_state=WorkflowState.APPROVED, status__in=(WorkStatus.DONE, WorkStatus.ARCHIVED))),
                name='grav_task_workflow_approval',
            ),
            models.CheckConstraint(
                condition=Q(workflow_position__isnull=True) | (Q(parent__isnull=False) & ~Q(status=WorkStatus.ARCHIVED)),
                name='grav_task_workflow_step',
            ),
            models.UniqueConstraint(fields=('parent', 'workflow_position'), name='grav_task_workflow_step_position'),
        ]


class OperatingTaskPredecessor(models.Model):
    """Additional finish-to-start edges. The legacy primary edge stays on the task."""

    task = models.ForeignKey(OperatingTask, on_delete=models.CASCADE, related_name='additional_predecessors')
    predecessor = models.ForeignKey(OperatingTask, on_delete=models.CASCADE, related_name='additional_dependants')

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=('task', 'predecessor'), name='grav_unique_task_predecessor'),
            models.CheckConstraint(condition=~Q(task=models.F('predecessor')), name='grav_task_predecessor_not_self'),
        ]


class OperatingTaskWorkflow(models.Model):
    """The task's template snapshot and versioned QA. Steps are ordinary subtasks."""

    task = models.OneToOneField(OperatingTask, on_delete=models.CASCADE, related_name='workflow')
    template = models.CharField(max_length=24)
    parts = models.JSONField()
    revision = models.PositiveIntegerField(default=1)
    # Retries of the same create request return the same task.
    creation_id = models.UUIDField(null=True, unique=True)
    creation_fingerprint = models.CharField(max_length=64, blank=True)
    final_approval = models.JSONField(default=dict, blank=True)
    studio_reviewers = models.JSONField(default=dict, blank=True)


class GoogleCalendarConnection(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='gravitas_google_calendar',
    )
    google_email = models.EmailField(blank=True)
    refresh_token_encrypted = models.TextField()
    granted_scopes = models.TextField(blank=True)
    calendar_id = models.CharField(max_length=255, default='primary')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class GoogleCalendarEventLink(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='gravitas_google_calendar_events',
    )
    meeting = models.ForeignKey(
        OperatingMeeting,
        on_delete=models.CASCADE,
        related_name='google_calendar_links',
    )
    calendar_id = models.CharField(max_length=255, default='primary')
    event_id = models.CharField(max_length=1024)
    html_link = models.URLField(max_length=1600, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'meeting'],
                name='unique_google_calendar_meeting_user',
            ),
        ]


class GoogleTaskLink(models.Model):
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='gravitas_google_task_links',
    )
    task = models.ForeignKey(
        OperatingTask,
        on_delete=models.CASCADE,
        related_name='google_task_links',
    )
    tasklist_id = models.CharField(max_length=255, default='@default')
    google_task_id = models.CharField(max_length=1024)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'task'],
                name='unique_google_task_user',
            ),
        ]



class GoogleTaskDeleteOutbox(models.Model):
    """Durable Google Tasks cleanup after a local task has already been deleted.

    Not tied to OperatingTask: its Google mapping must survive Django's cascade.
    The notification timer is responsible for retrying external failures.
    """
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE,
        related_name='gravitas_google_task_delete_jobs',
    )
    tasklist_id = models.CharField(max_length=255, default='@default')
    google_task_id = models.CharField(max_length=1024)
    task_id_at_deletion = models.BigIntegerField()
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now, db_index=True)
    last_error = models.CharField(max_length=160, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['next_attempt_at', 'id']
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'tasklist_id', 'google_task_id'],
                name='unique_google_task_delete_job',
            ),
        ]


class GoogleCalendarMeetingMinute(models.Model):
    workspace = models.ForeignKey(
        'core.Workspace',
        on_delete=models.CASCADE,
        related_name='google_calendar_meeting_minutes',
    )
    ical_uid = models.CharField(max_length=1024)
    google_event_id = models.CharField(max_length=1024, blank=True)
    title = models.CharField(max_length=500, blank=True)
    start_at = models.DateTimeField(blank=True, null=True)
    end_at = models.DateTimeField(blank=True, null=True)
    notes = models.TextField(blank=True)
    reference_url = models.URLField(max_length=1600, blank=True)
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name='gravitas_meeting_minutes_updated',
        blank=True,
        null=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-start_at', '-updated_at']
        constraints = [
            models.UniqueConstraint(
                fields=['workspace', 'ical_uid'],
                name='unique_google_calendar_minute_workspace_uid',
            ),
        ]


class GoogleCalendarMeetingAttachment(models.Model):
    minute = models.ForeignKey(
        GoogleCalendarMeetingMinute,
        on_delete=models.CASCADE,
        related_name='attachments',
    )
    uploader = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='gravitas_meeting_minute_attachments',
    )
    name = models.CharField(max_length=255)
    storage_path = models.CharField(max_length=1000)
    mime_type = models.CharField(max_length=160, blank=True)
    size = models.PositiveBigIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'id']




class OperatingTaskExternalLink(models.Model):
    """Task-owned bookmark: an external resource, not an uploaded file or source provenance."""
    task = models.ForeignKey(
        OperatingTask, on_delete=models.CASCADE, related_name='external_links')
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        blank=True, null=True, related_name='gravitas_task_external_links_added')
    title = models.CharField(max_length=200)
    url = models.URLField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'id']
        constraints = [
            models.UniqueConstraint(fields=['task', 'url'], name='grav_task_link_unique_url'),
        ]


class OperatingTaskConsolidation(models.Model):
    """Reversible logical alias. Both original tasks and their provenance survive.

    Never mutate the original task's owner, project, parent, source key,
    attached files, checklists, comments, activity events or canonical time logs.
    """
    source = models.OneToOneField(
        OperatingTask, on_delete=models.PROTECT, related_name='consolidation_alias')
    target = models.ForeignKey(
        OperatingTask, on_delete=models.PROTECT, related_name='consolidation_sources')
    reason = models.CharField(max_length=400)
    created_at = models.DateTimeField(auto_now_add=True)

    def clean(self):
        super().clean()
        if self.source_id == self.target_id:
            raise ValidationError('Cannot consolidate a task with itself.')
        if self.source_id and self.target_id:
            if (self.source.workspace_id != self.target.workspace_id or
                    self.source.project_id != self.target.project_id or
                    self.source.initiative_id != self.target.initiative_id or
                    self.source.owner_id != self.target.owner_id):
                raise ValidationError('Task consolidation cannot cross workspace, project, KR or owner.')

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=~Q(source=models.F('target')),
                name='grav_task_merge_not_self',
            ),
        ]


class OperatingTaskChecklistItem(models.Model):
    task = models.ForeignKey(OperatingTask, on_delete=models.CASCADE, related_name='checklist_items')
    title = models.CharField(max_length=500)
    is_completed = models.BooleanField(default=False, db_index=True)
    position = models.PositiveIntegerField(default=0, db_index=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='gravitas_operating_task_checklist_items',
    )
    completed_at = models.DateTimeField(blank=True, null=True)
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                    related_name='+')
    completed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                     related_name='+')
    edited_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name='+')
    edited_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['position', 'id']
        indexes = [
            models.Index(
                fields=['task', 'is_completed', 'position'],
                name='grav_check_task_done_pos',
            ),
        ]


class TaskNotificationPreference(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='gravitas_task_notification_preference',
    )
    email_enabled = models.BooleanField(default=True)
    telegram_enabled = models.BooleanField(default=True)
    task_changes_enabled = models.BooleanField(default=True)
    due_reminders_enabled = models.BooleanField(default=True)
    telegram_chat_id = models.BigIntegerField(blank=True, null=True, unique=True)
    telegram_username = models.CharField(max_length=64, blank=True)
    telegram_link_code = models.CharField(max_length=64, blank=True, unique=True, null=True)
    telegram_link_expires_at = models.DateTimeField(blank=True, null=True)
    telegram_connected_at = models.DateTimeField(blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class TelegramPulsarSession(models.Model):
    """Persistent conversational state for the authenticated Telegram Pulsar."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='gravitas_telegram_pulsar_session',
    )
    state = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)


class TaskNotificationOutbox(models.Model):
    class Channel(models.TextChoices):
        EMAIL = 'email', 'Email'
        TELEGRAM = 'telegram', 'Telegram'

    class Status(models.TextChoices):
        PENDING = 'pending', 'Pending'
        SENT = 'sent', 'Sent'
        FAILED = 'failed', 'Failed'

    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='gravitas_task_notification_outbox',
    )
    task = models.ForeignKey(
        OperatingTask,
        on_delete=models.SET_NULL,
        related_name='notification_outbox',
        blank=True,
        null=True,
    )
    channel = models.CharField(max_length=16, choices=Channel.choices)
    event_key = models.CharField(max_length=120)
    event_type = models.CharField(max_length=80)
    subject = models.CharField(max_length=300)
    body = models.TextField()
    payload = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING, db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    available_at = models.DateTimeField(default=timezone.now, db_index=True)
    sent_at = models.DateTimeField(blank=True, null=True)
    last_error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['created_at', 'id']
        constraints = [
            models.UniqueConstraint(
                fields=['recipient', 'channel', 'event_key'],
                name='unique_task_notification_delivery',
            ),
        ]
        indexes = [
            models.Index(
                fields=['status', 'available_at', 'created_at'],
                name='grav_task_notif_queue',
            ),
        ]


class OperatingTaskComment(models.Model):
    task = models.ForeignKey(OperatingTask, on_delete=models.CASCADE, related_name='board_comments')
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='gravitas_operating_task_comments',
    )
    body = models.TextField(max_length=10000)
    parent = models.ForeignKey('self', null=True, blank=True, on_delete=models.SET_NULL, related_name='replies')
    mentions = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        related_name='gravitas_operating_task_mentions',
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['created_at', 'id']


class TaskInAppNotification(models.Model):
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='gravitas_task_in_app_notifications',
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name='gravitas_task_notifications_authored',
        blank=True,
        null=True,
    )
    task = models.ForeignKey(
        OperatingTask,
        on_delete=models.SET_NULL,
        related_name='in_app_notifications',
        blank=True,
        null=True,
    )
    event_key = models.CharField(max_length=120)
    event_type = models.CharField(max_length=80)
    title = models.CharField(max_length=300)
    body = models.TextField(blank=True)
    payload = models.JSONField(default=dict, blank=True)
    read_at = models.DateTimeField(blank=True, null=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']
        constraints = [
            models.UniqueConstraint(
                fields=['recipient', 'event_key'],
                name='unique_task_in_app_notification',
            ),
        ]
        indexes = [
            models.Index(
                fields=['recipient', 'read_at', '-created_at'],
                name='grav_task_inapp_unread',
            ),
        ]


class OperatingTaskAttachment(models.Model):
    task = models.ForeignKey(OperatingTask, on_delete=models.CASCADE, related_name='board_attachments')
    uploader = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='gravitas_operating_task_attachments',
    )
    name = models.CharField(max_length=255)
    storage_path = models.CharField(max_length=1000)
    mime_type = models.CharField(max_length=160, blank=True)
    size = models.PositiveBigIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'id']
