"""Audit and activate the Annotation Forum bridge on the pinned live release."""

import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request


SITE = "https://graviquest.com"
FORUM = "https://forum.graviquest.com"
CALLBACK = SITE + "/api/forum/annotation-webhook/"
REVISION = "f0d8f567cb2c906a04aaf421ddc1b038bcb66f36"
BACKEND = Path("/opt/gravitas-backend")
PYTHON = BACKEND / ".venv/bin/python"
WEB = "gravitas-backend.service"
WORKER = "gravitas-annotation-forum.service"
FLAG = "GRAVITAS_ANNOTATION_FORUM_ENABLED"
API_KEY = "GRAVITAS_ANNOTATION_FORUM_API_KEY"
HOOK_SECRET = "GRAVITAS_ANNOTATION_FORUM_WEBHOOK_SECRET"
CONFIG = Path("/etc/gravitas/annotation-forum-production.env")
DROPIN = Path("/etc/systemd/system") / (WEB + ".d") / "90-annotation-forum-production.conf"
UNIT = Path("/etc/systemd/system") / WORKER
BLOBS = {
    "core/annotation_forum_worker.py": "511e075968bbb38b55aa8258a601347d42a2f70b",
    "core/annotation_forum.py": "4e48e27abbdb29843958ee2fa6a1de2c7ea7658c",
    "core/management/commands/process_annotation_forum.py": "8c1db6bd11cf4d68225481419c95639d0420eb35",
    "gravitas_backend/settings.py": "b44065fddbc4b6c9667b2a2e7f5347585ba9a601",
}

NATIVE = r"""
require "json"
require "securerandom"
abort unless Discourse.base_url == "https://forum.graviquest.com"
callback = "https://graviquest.com/api/forum/annotation-webhook/"
description = "GraviQuest Production Annotation Forum"
request = JSON.parse(STDIN.readline)
hook = WebHook.where(payload_url: callback).sole if WebHook.exists?(payload_url: callback)
key = ApiKey.active.with_key(request.fetch("api")).first unless request.fetch("api").empty?
names = %w[topic_created topic_revised topic_edited topic_destroyed topic_recovered
           post_created post_edited post_destroyed post_recovered like_created
           reviewable_created reviewable_updated category_updated category_destroyed
           topic_upvote topic_unvote voting_topic_upvote voting_topic_unvote]
events = WebHookEventType.where(name: names)
valid_hook = hook && hook.verify_certificate && hook.secret.to_s.length >= 32 &&
  hook.content_type == WebHook.content_types["application/json"] &&
  hook.web_hook_event_types.exists?(name: "post_created")

result = {hook_present: !!hook, hook_valid: !!valid_hook, hook_active: !!hook&.active,
          hook_matches_web: !!hook && hook.secret == request.fetch("secret"),
          native_api_key_active: !!key}
case request.fetch("operation")
when "prepare"
  abort if hook && !valid_hook
  abort if key.nil? && !request.fetch("api").empty?
  abort if hook && !request.fetch("secret").empty? && hook.secret != request.fetch("secret")
  abort unless events.exists?(name: "post_created")
  api = request.fetch("api")
  secret = hook&.secret || request.fetch("secret")
  secret = SecureRandom.hex(48) if secret.empty?
  abort unless secret.length >= 32
  ApiKey.transaction do
    if key.nil?
      abort if ApiKey.active.exists?(description: description)
      key = ApiKey.create!(created_by: Discourse.system_user, description: description, scope_mode: :global)
      api = key.key
    end
    unless hook
      WebHook.create!(payload_url: callback, content_type: WebHook.content_types["application/json"],
        last_delivery_status: WebHook.last_delivery_statuses[:inactive], secret: secret,
        verify_certificate: true, active: false, web_hook_event_types: events)
    end
  end
  result.merge!(api: api, secret: secret)
when "enable"
  abort unless valid_hook && key && result.fetch(:hook_matches_web)
  hook.update!(active: true) unless hook.active
  result[:hook_active] = true
end
puts "GQ_RESULT=" + JSON.generate(result)
"""

QUEUE = """
import json
import django
django.setup()
from core.annotation_forum import enabled
from core.annotation_forum_models import AnnotationForumEvent
from django.db import connection
from django.utils import timezone
rows = AnnotationForumEvent.objects.all()
waiting = rows.filter(finished_at__isnull=True)
print(json.dumps({
    'database_postgresql': connection.vendor == 'postgresql',
    'enabled': bool(enabled()),
    'pending': waiting.count(),
    'due': waiting.filter(available_at__lte=timezone.now()).count(),
    'pending_retries': waiting.filter(attempts__gt=0).count(),
    'finished_success': rows.filter(finished_at__isnull=False, error='').count(),
    'finished_error': rows.filter(finished_at__isnull=False).exclude(error='').count(),
}))
"""


class Halt(Exception):
    """Report a fixed diagnostic without exception details or subprocess output."""


def require(condition, label):
    if not condition:
        raise Halt(label)


def run(args, label, timeout=30, **kwargs):
    result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            timeout=timeout, **kwargs)
    require(result.returncode == 0, label)
    return result.stdout


def property_of(unit, name):
    return run(["systemctl", "show", unit, "-p", name, "--value"],
               "systemd_property_unavailable").decode().strip()


def process_env(unit):
    pid = int(property_of(unit, "MainPID"))
    if pid == 0:
        return {}
    values = (Path("/proc") / str(pid) / "environ").read_bytes()
    return dict(item.decode().split("=", 1) for item in values.split(b"\0") if b"=" in item)


def native(operation, env):
    command = ["docker", "exec", "-i", "-u", "discourse", "-w", "/var/www/discourse",
               "graviquest", "bundle", "exec", "rails", "runner", NATIVE]
    payload = {"operation": operation, "api": env.get(API_KEY, ""),
               "secret": env.get(HOOK_SECRET, "")}
    result = run(command, "native_forum_" + operation + "_failed", timeout=95,
                 input=json.dumps(payload).encode() + b"\n")
    lines = [line[10:] for line in result.splitlines() if line.startswith(b"GQ_RESULT=")]
    require(len(lines) == 1, "invalid_native_result")
    return json.loads(lines[0])


def report(label, values):
    print(label + " " + json.dumps(values, sort_keys=True), flush=True)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


HTTP = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


def http(url, headers=None, body=None):
    request = urllib.request.Request(url, data=body, headers=headers or {})
    try:
        with HTTP.open(request, timeout=8) as response:
            return response.status
    except urllib.error.HTTPError as error:
        return error.code


def health():
    return http(SITE + "/api/health/") == 200 and http(FORUM + "/srv/status") == 200


def signed_probe(secret):
    payload = b"{}"
    signature = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    headers = {"Content-Type": "application/json", "X-Discourse-Event": "ping",
               "X-Discourse-Event-Id": str(secrets.randbelow(10**16) + 10**16),
               "X-Discourse-Instance": FORUM,
               "X-Discourse-Event-Signature": "sha256=" + signature}
    require(http(CALLBACK, headers, payload) == 202, "signed_production_ping_failed")
    headers["X-Discourse-Event-Signature"] = "sha256=" + "0" * 64
    require(http(CALLBACK, headers, payload) == 403, "invalid_signature_not_rejected")
    report("receiver", {"valid_signature": 202, "invalid_signature": 403,
                        "ping_enqueues_event": False})


def queue(env):
    runtime_env = env | {"DJANGO_SETTINGS_MODULE": "gravitas_backend.settings",
                         "PYTHONDONTWRITEBYTECODE": "1"}
    result = run([str(PYTHON), "-c", QUEUE], "django_runtime_check_failed", env=runtime_env,
                 cwd=BACKEND, user="gravitas", group="gravitas", extra_groups=[])
    return json.loads(result)


def safe_config(text):
    pairs = dict(line.split("=", 1) for line in text.splitlines())
    require(set(pairs) == {FLAG, API_KEY, HOOK_SECRET} and pairs[FLAG] == "1"
            and all(re.fullmatch(r"[A-Za-z0-9_-]{32,256}", pairs[key])
                    for key in (API_KEY, HOOK_SECRET)), "invalid_managed_annotation_environment")
    return pairs


def write_if_missing(path, text, mode):
    if path.exists() or path.is_symlink():
        require(path.is_file() and not path.is_symlink() and path.stat().st_uid == 0
                and (path.stat().st_mode & 0o777) == mode and path.read_text() == text,
                "conflicting_managed_file_" + path.name)
        return False
    path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
    require(path.parent.resolve() == path.parent and path.parent.stat().st_uid == 0,
            "unsafe_configuration_directory")
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as pending:
        temporary = Path(pending.name)
        try:
            os.fchmod(pending.fileno(), mode)
            pending.write(text)
            pending.flush()
            os.fsync(pending.fileno())
            os.link(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    return True


def worker_unit():
    environment_files = property_of(WEB, "EnvironmentFiles")
    pattern = r"(/etc/gravitas/[a-zA-Z0-9_.-]+) \(ignore_errors=(yes|no)\)"
    matches = list(re.finditer(pattern, environment_files))
    require(not re.sub(pattern, "", environment_files).strip(),
            "unexpected_production_backend_environment_files")
    directives = []
    config_paths = []
    for match in matches:
        path, optional = match.groups()
        require("stag" not in path.lower(), "nonproduction_environment_file")
        config_paths.append(path)
        directives.append(("EnvironmentFile=-" if optional == "yes" else "EnvironmentFile=") + path)
    require(str(CONFIG) in config_paths and "/etc/gravitas/backend.env" in config_paths,
            "production_worker_environment_sources_missing")
    return "\n".join([
        "[Unit]", "Description=GraviQuest Production Annotation Forum worker",
        "After=network-online.target postgresql.service " + WEB,
        "Wants=network-online.target", "PartOf=" + WEB, "",
        "[Service]", "Type=simple", "User=gravitas", "Group=gravitas",
        "WorkingDirectory=" + str(BACKEND), *directives,
        "Environment=DJANGO_SETTINGS_MODULE=gravitas_backend.settings PYTHONDONTWRITEBYTECODE=1",
        "ExecStart=" + str(PYTHON) + " -m django process_annotation_forum --watch --expected-origin=" + SITE,
        "Restart=on-failure", "RestartSec=10", "TimeoutStopSec=30",
        "NoNewPrivileges=true", "PrivateTmp=true", "ProtectSystem=strict", "ProtectHome=true",
        "CPUQuota=30%", "MemoryMax=300M", "", "[Install]", "WantedBy=multi-user.target", "",
    ])


def await_health():
    for _ in range(15):
        try:
            if health():
                return
        except (OSError, urllib.error.URLError):
            pass
        time.sleep(2)
    raise Halt("production_health_did_not_recover")


def main():
    operation, = sys.argv[1:]
    require(operation in {"audit", "activate"} and os.geteuid() == 0, "invalid_maintenance_invocation")
    import fcntl
    lock = open("/run/lock/gravitas-annotation-production.lock", "w")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    require(Path("/etc/gravitas/last-successful-deploy-sha").read_text().strip() == REVISION,
            "live_revision_changed")
    for path, digest in BLOBS.items():
        data = (BACKEND / path).read_bytes()
        blob = b"blob " + str(len(data)).encode() + b"\0" + data
        require(hashlib.sha1(blob).hexdigest() == digest, "live_annotation_source_mismatch")
    report("live", {"revision": REVISION, "annotation_source_verified": True})
    require(health(), "production_website_or_forum_unhealthy")
    env = process_env(WEB)
    require(env, "production_backend_process_missing")
    website_ok = env.get("PUBLIC_BASE_URL", SITE).rstrip("/") == SITE
    forum_ok = env.get("GRAVITAS_FORUM_URL", "").rstrip("/") == FORUM
    report("backend_gate", {"feature_flag_enabled": env.get(FLAG) == "1",
                           "production_website_origin": website_ok, "production_forum_origin": forum_ok,
                           "annotation_api_key_present": bool(env.get(API_KEY)),
                           "webhook_secret_present": bool(env.get(HOOK_SECRET)),
                           "webhook_secret_minimum_length": len(env.get(HOOK_SECRET, "")) >= 32})
    worker_state = {label: property_of(WORKER, prop) for label, prop in (
        ("installed", "LoadState"), ("state", "ActiveState"), ("enablement", "UnitFileState"))}
    report("worker_before", worker_state)
    audit = native("audit", env)
    report("native_before", audit)
    report("queue_before", queue(env))
    if operation == "audit":
        return

    require(website_ok and forum_ok, "production_origins_require_operator_review")
    require(worker_state["installed"] == "not-found" or UNIT.is_file(),
            "worker_installed_outside_managed_path")
    require(not property_of(WORKER, "DropInPaths"), "worker_has_existing_overrides")
    require(not UNIT.exists() or CONFIG.is_file(), "existing_worker_has_unmanaged_configuration")
    require(not DROPIN.exists() or CONFIG.is_file(), "existing_annotation_dropin_without_configuration")

    dropin = "[Service]\nEnvironmentFile=" + str(CONFIG) + "\n"
    if CONFIG.exists() or CONFIG.is_symlink():
        require(CONFIG.is_file() and not CONFIG.is_symlink() and CONFIG.stat().st_uid == 0
                and (CONFIG.stat().st_mode & 0o777) == 0o600, "unsafe_existing_annotation_environment")
        intended = safe_config(CONFIG.read_text())
        require(all(not env.get(key) or env[key] == intended[key] for key in (API_KEY, HOOK_SECRET)),
                "active_annotation_credentials_conflict")
    else:
        intended = {key: env.get(key, "") for key in (API_KEY, HOOK_SECRET)}

    require(all(not value or re.fullmatch(r"[A-Za-z0-9_-]{32,256}", value)
                for key, value in intended.items() if key != FLAG),
            "unsupported_existing_credential_format")
    require(not intended[API_KEY] or all(intended[API_KEY] != env.get(key) for key in (
        "GRAVITAS_DISCOURSE_API_KEY", "GRAVITAS_DISCOURSE_LOGOUT_API_KEY")),
        "api_key_not_dedicated_to_annotation")
    provisioned = native("prepare", intended)
    config_text = f"{FLAG}=1\n{API_KEY}={provisioned['api']}\n{HOOK_SECRET}={provisioned['secret']}\n"
    intended = safe_config(config_text)
    write_if_missing(CONFIG, config_text, 0o600)
    changed_dropin = write_if_missing(DROPIN, dropin, 0o644)
    if changed_dropin:
        run(["systemctl", "daemon-reload"], "backend_dropin_reload_failed")

    worker_text = worker_unit()
    changed_worker = write_if_missing(UNIT, worker_text, 0o644)
    if changed_worker:
        run(["systemd-analyze", "verify", str(UNIT)], "worker_unit_validation_failed")
        run(["systemctl", "daemon-reload"], "worker_install_reload_failed")
    if any(env.get(key) != value for key, value in intended.items()):
        run(["systemctl", "restart", WEB], "backend_restart_for_configuration_failed", timeout=90)
        await_health()
        env = process_env(WEB)
    require(all(env.get(key) == value for key, value in intended.items()),
            "backend_did_not_load_validated_annotation_configuration")
    queue_state = queue(env)
    report("queue_after_configuration", queue_state)
    require(queue_state["enabled"] and queue_state["database_postgresql"], "bridge_runtime_not_enabled")
    username = env.get("GRAVITAS_DISCOURSE_API_USERNAME", "system")
    require(http(FORUM + "/review.json?status=pending&limit=1",
                 {"Accept": "application/json", "Api-Key": intended[API_KEY], "Api-Username": username}) == 200,
            "production_api_key_permissions_check_failed")
    signed_probe(intended[HOOK_SECRET])
    run(["systemctl", "enable", "--now", WORKER], "worker_enable_failed")
    pid = property_of(WORKER, "MainPID")
    for _ in range(6):
        time.sleep(2)
        require(pid != "0" and property_of(WORKER, "MainPID") == pid
                and property_of(WORKER, "ActiveState") == "active", "worker_not_stable")
    live = process_env(WORKER)
    require(all(live.get(key) == value for key, value in intended.items()), "worker_configuration_mismatch")
    worker_proc = Path("/proc") / pid
    require((worker_proc / "cwd").resolve() == BACKEND.resolve()
            and (worker_proc / "exe").resolve() == PYTHON.resolve()
            and str(PYTHON).encode() == (worker_proc / "cmdline").read_bytes().split(b"\0", 1)[0],
            "worker_runtime_mismatch")
    runtime = run([str(PYTHON), "--version"], "python_version_unavailable").decode().strip()
    report("worker_after", {"revision": REVISION, "python": runtime, "active": True,
                            "enabled": property_of(WORKER, "UnitFileState") == "enabled"})
    require(native("enable", intended)["hook_active"], "native_webhook_activation_failed")
    report("native_after", native("audit", intended))
    report("queue_after", queue(env))
    require(health(), "production_health_failed_after_activation")


if __name__ == "__main__":
    try:
        main()
    except Halt as error:
        sys.exit("Maintenance stopped: " + str(error))
    except Exception as error:
        sys.exit("Maintenance stopped: " + type(error).__name__)
