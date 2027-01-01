from django.contrib import admin
from django.urls import include, path
from core import annotation_forum
from core import forum
from core.forum_moderation import forum_moderation_classify

from core.ai_mindmap import generate_mindmap_ai
from core.annotation_api import annotation_detail, annotations
from core.assistant_api import assistant_ask
from core.ai_provider_api import ai_provider_detail, ai_providers
from core.content_api import content_page
from core.kms_api import kms_state
from core.layer_guards import require_core, require_lms, require_research_or_core
from core.legacy_folder_cleanup import project_legacy_folders
from core.nextcloud_notes_fast_api import native_notes_fast
from core.nextcloud_public_api import nextcloud_client_credentials_canonical, nextcloud_status_canonical
from core.readly_access import readly_scope
from core.openedx_sso import session_status as openedx_session_status
from core.nextcloud_oidc_logout import end_session as nextcloud_end_session
from core.oidc_provider import (
    nextcloud_sso, workspace_signin,
    oidc_authorize,
    oidc_discovery,
    oidc_jwks,
    oidc_token,
    oidc_userinfo,
)
from core.operating_api_v4 import operating_dashboard, milestones, risks, tasks, work_packages
from core.project_cockpit_v2 import project_cockpit
from core.pulsar_api import public_pulsar_ask
from core.pulsar_feedback_api import response_feedback
from core.pulsar_profile_api import pulsar_memory_profile
from core.pulsar_runtime_api import pulsar_runtime_status
from core import pulsar_control_api
from core.pulsar_memory_api import pulsar_memories, pulsar_memory_disable, pulsar_thread_state
from core.pulsar_agent_api import pulsar_agent_run
from core.pulsar_schedule_api import pulsar_reminders, pulsar_reminder_detail
from core.lab_api import public_lab_detail, public_labs, run_lab_file, public_lab_coach
from core.lab_knowledge import public_knowledge, public_scenarios, lab_snapshots
from core.project_space_api import platform_projects_with_space
from core.project_integrations import project_integration_catalog, project_tool_selection, start_first_research_project
from core.project_external_datasets import external_datasets, external_dataset_rows
from core.project_plugin_runtime import builtin_plugin_catalog, run_builtin_plugin
from core.project_private_pulsar_merge import private_merge_proposal
from core.project_provider_api import (
    project_provider_catalog, project_provider, project_private_git_commits, project_plugin_states,
)
from core.project_buffered_sync_api import (
    project_draft_files, project_draft, project_draft_push,
)
from core.project_operational_tools import (
    operational_tool_status, project_git, project_git_commits,
    project_data_tables, project_data_table_detail, project_data_rows,
    project_data_row_detail, project_experiment_journal,
)
from core.research_deliverable_api import project_deliverable_detail
from core.research_intelligence_api import research_intelligence, research_intelligence_saved, research_intelligence_sources
from core.research_milestone_api import project_milestone_detail, project_milestones
from core.roadmap_okr import roadmap_okr_sync
from core.space_api import space_tree
from core.space_full_api import (
    space_item_detail,
    space_items,
    space_node_detail,
    space_note_full,
    space_notes_full,
    space_project_full,
    space_sync_full,
)
from core.space_reconcile_full import reconcile_space_complete
from core.structural_access_api import (
    platform_dashboard_acl_safe,
    platform_file_upload_strict,
    platform_project_detail_acl_safe,
    project_application_detail_synced,
    project_nextcloud_sync_manage,
    research_request_detail_synced,
)
from core.shared_service_access import (
    entity_links_layer_safe,
    platform_file_download_layer_safe,
    platform_resource_detail_layer_safe,
    platform_resources_layer_safe,
    shared_file_download_core_safe,
    shared_link_core_safe,
    shared_task_detail_layer_safe,
    shared_with_me_layer_safe,
)
from core.sharing_consistency_api import sharing_v5
from core.workspace_studio_calendar_watch import WEBHOOK_PATH, google_calendar_notification
from core.workspace_studio_selection import studio_selection
from core.workspace_studio_api import (
    studio_google_calendar, canonical_studio_redirect,
    studio_task_schedule,
    studio_csrf, studio_dependency, studio_meeting, studio_project_canvas, studio_shell, studio_state, studio_task, studio_task_content, studio_task_details,
)
from core.workspace_pages_api import workspace_page_detail, workspace_pages

from core.workspace_studio_projects import (
    studio_idea, studio_meeting_series, studio_milestone, studio_notebook, studio_preferences, studio_project, studio_project_note, studio_result, studio_review, studio_profile, studio_template,
    studio_template_version,
)
from core.workspace_studio_evidence import studio_calendar_note, studio_notebook_image
from core.workspace_studio_context_notes import (
    studio_context_attachment, studio_context_note, studio_context_notes, studio_mentions,
)
from core.workspace_studio_data_management import studio_data_management
from core.workspace_meeting_import import studio_meeting_import
from core.workspace_studio_report_data import studio_project_report_data
from core.workspace_studio_okrs import studio_okrs
from core.workspace_studio_settings import studio_add_member, studio_area, studio_okr_owner, studio_review_interval, studio_shared_calendar
from core.workspace_studio_my_work import studio_my_work, peer_board
from core.studio_bank import content_bank, bank_image
from core.studio_idea_api import (idea_conflict, idea_diff, idea_history, idea_restore, idea_sync_control, idea_sync_status)
from core.studio_reminders import reminders, remind_task
from core.workspace_studio_workflow_review import studio_workflow_review, studio_workflow_review_queue
from core.workspace_studio_activity import studio_admin_activity
from core.workspace_studio_talk import studio_talk

urlpatterns = [
    path('api/workspace-v2/studio/', studio_shell),
    path('workspace/core', canonical_studio_redirect),
    path('workspace/core/', canonical_studio_redirect),
    path('workspace/core/studio', studio_shell),
    path('workspace/core/studio/', studio_shell),
    path('workspace-v2', studio_shell),
    path('workspace-v2/', studio_shell),
    path('api/workspace-v2/state/', studio_state),
    path('api/workspace-v2/context-notes/', studio_context_notes),
    path('api/workspace-v2/context-notes/<int:note_id>/', studio_context_note),
    path('api/workspace-v2/context-notes/<int:note_id>/attachments/<int:attachment_id>/', studio_context_attachment),
    path('api/workspace-v2/mentions/', studio_mentions),
    path('api/workspace-v2/data-management/', studio_data_management),
    path('api/workspace-v2/my-work/<int:member_id>/', peer_board),
    path('api/workspace-v2/content-bank/', content_bank),
    path('api/workspace-v2/content-bank/sync/', idea_sync_control),
    path('api/workspace-v2/content-bank/sync-status/', idea_sync_status),
    path('api/workspace-v2/content-bank/<int:card_id>/history/', idea_history),
    path('api/workspace-v2/content-bank/<int:card_id>/diff/', idea_diff),
    path('api/workspace-v2/content-bank/<int:card_id>/restore/', idea_restore),
    path('api/workspace-v2/content-bank/conflicts/<uuid:conflict_id>/', idea_conflict),
    path('api/workspace-v2/content-bank/images/<int:pk>/', bank_image),
    path('api/workspace-v2/reminders/', reminders),
    path('api/workspace-v2/talk/', studio_talk),
    path('api/workspace-v2/tasks/<int:task_id>/reminder/', remind_task),
    path('api/workspace-v2/my-work/', studio_my_work),
    path('api/workspace-v2/pulsar/overview/', pulsar_control_api.overview),
    path('api/workspace-v2/pulsar/feedback/', pulsar_control_api.feedback),
    path('api/workspace-v2/pulsar/requests/', pulsar_control_api.requests),
    path('api/workspace-v2/pulsar/requests/<str:request_id>/', pulsar_control_api.request_detail),
    path('api/workspace-v2/pulsar/requests/<str:request_id>/content/', pulsar_control_api.request_content),
    path('api/workspace-v2/pulsar/knowledge/', pulsar_control_api.knowledge),
    path('api/workspace-v2/pulsar/knowledge/<int:entry_id>/content/', pulsar_control_api.knowledge_content),
    path('api/workspace-v2/pulsar/providers/', pulsar_control_api.providers),
    path('api/workspace-v2/pulsar/memory/', pulsar_control_api.memory),
    path('api/workspace-v2/pulsar/memory/<int:entry_id>/content/', pulsar_control_api.memory_content),
    path('api/workspace-v2/pulsar/threads/<int:thread_id>/', pulsar_control_api.thread),
    path('api/workspace-v2/pulsar/evaluation/', pulsar_control_api.evaluation),
    path('api/workspace-v2/pulsar/evaluation/run/', pulsar_control_api.run_evaluation),
    path('api/workspace-v2/projects/', studio_project),
    path('api/workspace-v2/projects/<int:project_id>/', studio_project),
    path('api/workspace-v2/notebook/', studio_notebook),
    path('api/workspace-v2/projects/<int:project_id>/notes/', studio_project_note),
    path('api/workspace-v2/projects/<int:project_id>/notes/<int:note_id>/', studio_project_note),
    path('api/workspace-v2/projects/<int:project_id>/report-data/', studio_project_report_data),
    path('api/workspace-v2/calendar/google/', studio_google_calendar),
    path(WEBHOOK_PATH.lstrip('/'), google_calendar_notification),
    path('api/workspace-v2/calendar/notes/', studio_calendar_note),
    path('api/workspace-v2/calendar/notes/<int:note_id>/', studio_calendar_note),
    path('api/workspace-v2/notebook/images/', studio_notebook_image),
    path('api/workspace-v2/notebook/images/<uuid:image_id>/', studio_notebook_image),
    path('api/workspace-v2/projects/<int:project_id>/milestones/', studio_milestone),
    path('api/workspace-v2/projects/<int:project_id>/milestones/<int:milestone_id>/', studio_milestone),
    path('api/workspace-v2/projects/<int:project_id>/review/', studio_review),
    path('api/workspace-v2/projects/<int:project_id>/workflow-review/', studio_workflow_review),
    path('api/workspace-v2/admin/workflow-reviews/', studio_workflow_review_queue),
    path('api/workspace-v2/admin/activity/', studio_admin_activity),
    path('api/workspace-v2/ideas/', studio_idea),
    path('api/workspace-v2/ideas/<int:idea_id>/', studio_idea),
    path('api/workspace-v2/results/<int:result_id>/', studio_result),
    path('api/workspace-v2/preferences/', studio_preferences),
    path('api/workspace-v2/review-interval/', studio_review_interval),
    path("api/workspace-v2/calendar/shared/", studio_shared_calendar),
    path('api/workspace-v2/profile/', studio_profile),
    path('api/workspace-v2/areas/', studio_area),
    path('api/workspace-v2/areas/<int:process_id>/', studio_area),
    path('api/workspace-v2/okrs/', studio_okrs),
    path('api/workspace-v2/okr-owner/<str:item_type>/<int:item_id>/', studio_okr_owner),
    path('api/workspace-v2/members/', studio_add_member),
    path('api/workspace-v2/members/<int:user_id>/', studio_profile),
    path('api/workspace-v2/templates/', studio_template),
    path('api/workspace-v2/templates/<int:template_id>/revisions/<int:number>/', studio_template_version),
    path('api/workspace-v2/csrf/', studio_csrf),
    path('api/workspace-v2/transfer/', studio_selection),
    path('api/workspace-v2/tasks/', studio_task),
    path('api/workspace-v2/schedule/', studio_task_schedule),
    path('api/workspace-v2/tasks/<int:task_id>/', studio_task),
    path('api/workspace-v2/tasks/<int:task_id>/details/', studio_task_details),
    path('api/workspace-v2/tasks/<int:task_id>/<slug:kind>/', studio_task_content),
    path('api/workspace-v2/tasks/<int:task_id>/<slug:kind>/<int:item_id>/', studio_task_content),
    path('api/workspace-v2/dependencies/', studio_dependency),
    path('api/workspace-v2/meetings/', studio_meeting),
    path('api/workspace-v2/meetings/import/', studio_meeting_import),
    path('api/workspace-v2/meetings/<str:meeting_id>/', studio_meeting),
    path('api/workspace-v2/meeting-series/<int:series_id>/', studio_meeting_series),
    path('api/workspace-v2/projects/<int:project_id>/canvas/', studio_project_canvas),
    path('api/forum/config/', forum.forum_config),
    path('api/forum/moderation/classify/', forum_moderation_classify),
    path('api/forum/start/', forum.forum_start),
    path('api/forum/open/<slug:content_key>/', forum.forum_open),
    path('api/forum/feed/', forum.forum_feed),
    path('api/forum/discussions/<slug:content_key>/', forum.forum_discussion),
    path('api/forum/annotation-webhook/', annotation_forum.webhook),
    path('api/forum/annotations/<int:comment_id>/vote/', annotation_forum.vote),
    path('api/forum/sso/', forum.forum_sso),
    path('api/forum/resume/', forum.forum_resume),
    path('api/forum/avatar/<str:token>/', forum.forum_avatar),
    path('api/forum/logout/', forum.forum_logout, name='forum-logout'),
    path('api/forum/signed-out/', forum.forum_logout_landing),
    path('admin/', admin.site.urls),
    path('api/oidc/.well-known/openid-configuration', oidc_discovery),
    path('api/auth/workspace/start/', workspace_signin),
    path('api/oidc/authorize/', oidc_authorize),
    path('api/oidc/token/', oidc_token),
    path('api/oidc/jwks/', oidc_jwks),
    path('api/oidc/readly/', readly_scope),
    path('api/oidc/openedx/', openedx_session_status),
    path('api/oidc/userinfo/', oidc_userinfo),
    path('api/oidc/end-session/', nextcloud_end_session),
    path('api/operating/roadmap-sync/', roadmap_okr_sync),
    path('api/platform/mindmaps/<int:map_id>/ai/', require_research_or_core(generate_mindmap_ai)),
    path('api/labs/', public_labs),
    path('api/labs/<slug:slug>/knowledge/', public_knowledge),
    path('api/labs/<slug:slug>/knowledge/<slug:document>/', public_knowledge),
    path('api/labs/<slug:slug>/scenarios/', public_scenarios),
    path('api/labs/<slug:slug>/snapshots/', lab_snapshots),
    path('api/labs/<slug:slug>/', public_lab_detail),
    path('api/labs/<slug:slug>/coach/', public_lab_coach),
    path('lab-run/<slug:slug>/', run_lab_file),
    path('lab-run/<slug:slug>/<path:file_path>', run_lab_file),
    path('api/platform/ai/providers/', ai_providers),
    path('api/platform/ai/ask/', assistant_ask),
    path('api/platform/pulsar/profile/', pulsar_memory_profile),
    path('api/platform/pulsar/runtime-status/', pulsar_runtime_status),
    path('api/platform/pulsar/memories/', pulsar_memories),
    path('api/platform/pulsar/memories/<int:memory_id>/disable/', pulsar_memory_disable),
    path('api/platform/pulsar/threads/<str:thread_key>/', pulsar_thread_state),
    path('api/platform/pulsar/agent/', pulsar_agent_run),
    path('api/platform/pulsar/reminders/', pulsar_reminders),
    path('api/platform/pulsar/reminders/<str:run_id>/', pulsar_reminder_detail),
    path('api/platform/admin/pulsar/overview/', pulsar_control_api.overview),
    path('api/platform/admin/pulsar/feedback/', pulsar_control_api.feedback),
    path('api/platform/admin/pulsar/requests/', pulsar_control_api.requests),
    path('api/platform/admin/pulsar/requests/<str:request_id>/', pulsar_control_api.request_detail),
    path('api/platform/admin/pulsar/requests/<str:request_id>/content/', pulsar_control_api.request_content),
    path('api/platform/admin/pulsar/knowledge/', pulsar_control_api.knowledge),
    path('api/platform/admin/pulsar/knowledge/<int:entry_id>/content/', pulsar_control_api.knowledge_content),
    path('api/platform/admin/pulsar/providers/', pulsar_control_api.providers),
    path('api/platform/admin/pulsar/memory/', pulsar_control_api.memory),
    path('api/platform/admin/pulsar/memory/<int:entry_id>/content/', pulsar_control_api.memory_content),
    path('api/platform/admin/pulsar/threads/<int:thread_id>/', pulsar_control_api.thread),
    path('api/platform/admin/pulsar/evaluation/', pulsar_control_api.evaluation),
    path('api/platform/admin/pulsar/evaluation/run/', pulsar_control_api.run_evaluation),
    path('api/pulsar/ask/', public_pulsar_ask),
    path('api/pulsar/feedback/', response_feedback),
    path('api/platform/ai/providers/<int:provider_id>/', ai_provider_detail),
    path('api/platform/space/tree/', require_research_or_core(space_tree)),
    path('api/platform/space/nodes/<int:node_id>/', require_research_or_core(space_node_detail)),
    path('api/platform/space/projects/<int:project_id>/', require_research_or_core(space_project_full)),
    path('api/platform/space/notes/', require_research_or_core(space_notes_full)),
    path('api/platform/space/notes/<int:resource_id>/', require_research_or_core(space_note_full)),
    path('api/platform/space/items/', require_research_or_core(space_items)),
    path('api/platform/space/items/<int:item_id>/', require_research_or_core(space_item_detail)),
    path('api/platform/space/sync/', require_research_or_core(space_sync_full)),
    path('api/platform/space/reconcile/', require_research_or_core(reconcile_space_complete)),
    path('api/platform/pages/', require_research_or_core(workspace_pages)),
    path('api/platform/pages/<str:page_id>/', require_research_or_core(workspace_page_detail)),
    path('api/platform/kms/state/', require_lms(kms_state)),
    # Space-aware project creation is canonical for the workspace UI. Existing
    # integrations that omit space_category_id are delegated unchanged to the
    # legacy platform creator.
    # A new verified account may inspect the public tool catalog before its first project.
    path('api/platform/project-integrations/', project_integration_catalog),
    path('api/platform/research/start-project/', start_first_research_project),
    path('api/platform/projects/<int:project_id>/tools/providers/', require_research_or_core(project_provider_catalog)),
    path('api/platform/projects/<int:project_id>/tools/providers/<str:kind>/', require_research_or_core(project_provider)),
    path('api/platform/projects/<int:project_id>/tools/private-git/commits/', require_research_or_core(project_private_git_commits)),
    path('api/platform/projects/<int:project_id>/tools/plugins/', require_research_or_core(project_plugin_states)),
    path('api/platform/projects/<int:project_id>/tools/external/datasets/', require_research_or_core(external_datasets)),
    path('api/platform/projects/<int:project_id>/tools/external/datasets/<str:dataset_id>/rows/', require_research_or_core(external_dataset_rows)),
    path('api/platform/projects/<int:project_id>/tools/builtin/', require_research_or_core(builtin_plugin_catalog)),
    path('api/platform/projects/<int:project_id>/tools/builtin/<str:plugin_id>/run/', require_research_or_core(run_builtin_plugin)),
    path('api/platform/projects/<int:project_id>/drafts/<int:file_id>/private-merge/', require_research_or_core(private_merge_proposal)),

    path('api/platform/projects/<int:project_id>/drafts/', require_research_or_core(project_draft_files)),
    path('api/platform/projects/<int:project_id>/drafts/<int:file_id>/', require_research_or_core(project_draft)),
    path('api/platform/projects/<int:project_id>/drafts/<int:file_id>/push/', require_research_or_core(project_draft_push)),
    # Isolated selection metadata write: no canonical Nextcloud document update.
    path('api/platform/projects/<int:project_id>/tools/selection/', require_research_or_core(project_tool_selection)),
    path('api/platform/projects/<int:project_id>/tools/status/', require_research_or_core(operational_tool_status)),
    path('api/platform/projects/<int:project_id>/tools/git/', require_research_or_core(project_git)),
    path('api/platform/projects/<int:project_id>/tools/git/commits/', require_research_or_core(project_git_commits)),
    path('api/platform/projects/<int:project_id>/tools/data/tables/', require_research_or_core(project_data_tables)),
    path('api/platform/projects/<int:project_id>/tools/data/tables/<int:table_id>/', require_research_or_core(project_data_table_detail)),
    path('api/platform/projects/<int:project_id>/tools/data/tables/<int:table_id>/rows/', require_research_or_core(project_data_rows)),
    path('api/platform/projects/<int:project_id>/tools/data/tables/<int:table_id>/rows/<int:row_id>/', require_research_or_core(project_data_row_detail)),
    path('api/platform/projects/<int:project_id>/experiments/<int:experiment_id>/journal/', require_research_or_core(project_experiment_journal)),
    path('api/platform/projects/', require_research_or_core(platform_projects_with_space)),
    # Threaded document annotations are separate from general project
    # discussion and inherit the project's Research/Core product gate.
    path('api/platform/annotations/', require_research_or_core(annotations)),
    path('api/platform/annotations/<int:annotation_id>/', require_research_or_core(annotation_detail)),
    # Safe cleanup for the six fixed folders created by older Gravitas builds.
    # This route precedes core.urls so it remains canonical even as the legacy
    # project API surface evolves.
    path('api/platform/projects/<int:project_id>/legacy-folders/', project_legacy_folders),
    # These canonical wrappers intentionally precede the legacy core.urls
    # routes with the same URLs.
    path('api/platform/nextcloud/', require_research_or_core(nextcloud_status_canonical)),
    path('api/platform/nextcloud/client-credentials/', require_research_or_core(nextcloud_client_credentials_canonical)),
    path('api/platform/nextcloud/sso/', nextcloud_sso),
    # Notes first paint is local-only. The existing sync endpoint still performs
    # the full conflict-safe reconciliation after the page has rendered.
    path('api/platform/nextcloud/notes/', require_research_or_core(native_notes_fast)),
    path('api/platform/dashboard/', platform_dashboard_acl_safe),
    path('api/platform/research-intelligence/', require_core(research_intelligence)),
    path('api/platform/research-intelligence/saved/', require_core(research_intelligence_saved)),
    path('api/platform/research-intelligence/sources/', require_core(research_intelligence_sources)),
    path('api/platform/projects/<int:project_id>/', platform_project_detail_acl_safe),
    path('api/platform/links/', entity_links_layer_safe),
    path('api/platform/share/', sharing_v5),
    # Shared-service routes need both object ACL and product-layer entitlement.
    # A stale direct grant must not manufacture Core access, while a task that
    # physically lives in Core but belongs to a Research project stays a
    # Research object for entitlement purposes.
    path('api/platform/resources/', platform_resources_layer_safe),
    path('api/platform/resources/<int:resource_id>/', platform_resource_detail_layer_safe),
    path('api/platform/files/<int:resource_id>/download/', platform_file_download_layer_safe),
    path('api/platform/tasks/<int:task_id>/', shared_task_detail_layer_safe),
    path('api/platform/shared-with-me/', shared_with_me_layer_safe),
    # Close historical Layer-5 public links without breaking legitimate
    # Research/client share links.
    path('api/platform/shared/<uuid:token>/', shared_link_core_safe),
    path('api/platform/shared/<uuid:token>/download/', shared_file_download_core_safe),
    path('api/platform/projects/<int:project_id>/cockpit/', require_research_or_core(project_cockpit)),
    # Research milestones share the canonical Core operating objects, but the
    # Research surface owns their project ACL and mutation controls.
    path('api/platform/projects/<int:project_id>/milestones/', require_research_or_core(project_milestones)),
    path('api/platform/projects/<int:project_id>/milestones/<int:milestone_id>/', require_research_or_core(project_milestone_detail)),
    path('api/platform/projects/<int:project_id>/deliverables/<int:deliverable_id>/', require_research_or_core(project_deliverable_detail)),
    # Structural access guards: explicit invalid workspace ids must not fall
    # back to Personal, ACL reconciliation is manager-only, and project access
    # changes must stay synchronized with native Nextcloud membership.
    path('api/platform/files/upload/', platform_file_upload_strict),
    path('api/platform/projects/<int:project_id>/nextcloud/sync/', project_nextcloud_sync_manage),
    path('api/platform/research-requests/<int:request_id>/', research_request_detail_synced),
    path('api/platform/projects/<int:project_id>/applications/<int:application_id>/', project_application_detail_synced),
    # Bridge Core planning to the separate canonical Research workspace. These
    # routes intentionally shadow the legacy operating endpoints in core.urls.
    path('api/operating/dashboard/', require_core(operating_dashboard)),
    path('api/operating/milestones/', require_core(milestones)),
    path('api/operating/work-packages/', require_core(work_packages)),
    path('api/operating/tasks/', require_core(tasks)),
    path('api/operating/risks/', require_core(risks)),
    path('api/', include('core.urls')),
    path('content/<slug:slug>/', content_page),
]
