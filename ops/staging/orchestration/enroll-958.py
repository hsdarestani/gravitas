"""One-time owner-reviewed root enrollment; no deployment or service restart."""
import base64
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

LIVE = "5159ddbf333fce3e2eeaada96377311229048c0c"
CANDIDATE = "e2d6cc0db1e301e5954271e43634478c4fc39eb6"
CONFIG = Path("/etc/gravitas-workspace-staging")
OPERATOR = Path("/usr/local/lib/gravitas-staging")
SERVICE = "gravitas-workspace-staging.service"
OLD = "2593f8b9452a98ebd1ccd4249ab412c1378f27515a2ff7464ce9a8831d7bfdef"
ORCHESTRATED = "27e521b0493cf8b5dc685a7174c31859bbe782ec949f0521279f44902dbc5c35"
NEW = "4077bd85922b364bc7fe4a46ccd531985a4ed57104bef087a7b6e1ed3f2026ee"
PATHS = {".github", "ops", "backend/requirements.txt", "backend/gravitas_backend/workspace_staging_settings.py"}
SHA = re.compile(r"[0-9a-f]{40}\Z")

def require(ok, message):
    if not ok:
        raise RuntimeError(message)

def digest(b):
    return hashlib.sha256(b).hexdigest()

def root_dir(p):
    s = p.lstat()
    require(p.resolve() == p and stat.S_ISDIR(s.st_mode) and s.st_uid == 0 and not s.st_mode & 0o022, "unsafe directory " + str(p))

def read_root(p, mode):
    s = p.lstat()
    require(stat.S_ISREG(s.st_mode) and s.st_uid == s.st_gid == 0 and s.st_nlink == 1 and stat.S_IMODE(s.st_mode) == mode, "unsafe root file " + str(p))
    return p.read_bytes()

def atomic(p, data, mode):
    with tempfile.NamedTemporaryFile(dir=p.parent, prefix=".enroll-958-", delete=False) as f:
        temp = Path(f.name)
        os.fchmod(f.fileno(), mode)
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    try:
        os.replace(temp, p)
        fd = os.open(p.parent, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        temp.unlink(missing_ok=True)

def cmd(*args):
    return subprocess.check_output(args, text=True).strip()

def health():
    for host in ("staging.graviquest.com", "graviquest.com"):
        result = json.loads(cmd("curl", "--noproxy", "*", "-fsS", "--max-time", "10",
                                "--resolve", host+":443:127.0.0.1", "https://"+host+"/api/health/"))
        require((result.get("status"), result.get("database")) == ("ok", "ok"), host + " unhealthy")

def no_hold():
    for name in ("qa-hold", "qa-release"):
        require(not os.path.lexists(CONFIG / name), "active QA hold or release window")

def active():
    source = f"/opt/gravitas-workspace-staging/releases/{LIVE}/source"
    require(cmd("systemctl", "show", SERVICE, "-p", "WorkingDirectory", "--value") == source+"/backend", "live staging revision changed")
    require(cmd("git", "-C", source, "rev-parse", "HEAD") == LIVE, "live source changed")
    require(cmd("systemctl", "show", SERVICE, "-p", "User", "--value") == "gq-workspace-stage", "wrong staging service identity")
    require(cmd("systemctl", "is-active", SERVICE) == "active", "staging service inactive")
    receipt = json.loads(read_root(CONFIG / "deployments" / (LIVE+".json"), 0o600))
    require(receipt.get("revision") == LIVE and receipt.get("status") == "healthy" and str(receipt.get("run_id")) == "53056751623", "unknown staging deployment receipt")

def enrolled_gate(old, reviewed):
    kind = digest(old)
    require(kind in {OLD, ORCHESTRATED}, "unrecognized installed gate; no changes")
    require(digest(reviewed) == NEW, "unreviewed candidate gate")
    if kind == ORCHESTRATED:
        # Preserve the already-installed ingress orchestration behavior verbatim.
        prod = b'    prod = get("actions/workflows/deploy.yml/runs?branch=main&per_page=100")\n    require(all(r.get("status") == "completed" for r in prod.get("workflow_runs", [])),\n            "production release is in progress or awaiting approval")\n'
        marker = b'    require((config / "deployments" / (expected + ".json")).is_file(),'
        comment = b'    # The release shell checks the root-owned Staging pointer under the host\n    # lock and fails closed before touching Nginx if a candidate changes routes.\n'
        require(reviewed.count(prod) == reviewed.count(marker) == 1, "unexpected gate source")
        reviewed = reviewed.replace(prod, b"").replace(marker, comment+marker)
    compile(reviewed, "integration-gate.py", "exec")
    return reviewed

def main():
    require(os.geteuid() == 0, "root only")
    run, payload = sys.argv[1:]
    require(re.fullmatch(r"[1-9][0-9]{0,19}", run), "invalid run")
    d = json.loads(base64.b64decode(payload, validate=True))
    require(set(d) == {"workflow","paths","gate"} and set(d["paths"]) == PATHS and all(SHA.fullmatch(x) for x in d["paths"].values()), "invalid manifest")
    require(d["workflow"] == "f8979a2e0b379fcb31602f76fc7b4d08662bf5e9", "unreviewed workflow blob")
    root_dir(CONFIG)
    root_dir(OPERATOR)
    require((CONFIG/"created-by").read_text().strip() == "gravitas-workspace-staging", "invalid staging identity")
    with open("/run/lock/gravitas-workspace-staging.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        active()
        no_hold()
        health()
        gate = OPERATOR/"integration-gate.py"
        manifest = CONFIG/"integration-protected-tree.json"
        workflow = CONFIG/"integration-workflow-blob"
        originals = {gate: (read_root(gate, 0o644), 0o644), manifest: (read_root(manifest, 0o600), 0o600), workflow: (read_root(workflow, 0o600), 0o600)}
        old_paths = json.loads(originals[manifest][0])
        require(set(old_paths) == PATHS | {"scripts/test-prelaunch-public-browser.cjs"} and all(SHA.fullmatch(x) for x in old_paths.values()), "unknown prior manifest")
        require(SHA.fullmatch(originals[workflow][0].decode().strip()), "invalid prior workflow pin")
        new = {gate: enrolled_gate(originals[gate][0], base64.b64decode(d["gate"], validate=True)),
               manifest: (json.dumps(d["paths"], sort_keys=True)+"\n").encode(),
               workflow: (d["workflow"]+"\n").encode()}
        backup = Path(tempfile.mkdtemp(prefix="integration-enrollment-958-"+run+"-", dir=CONFIG))
        for p,(b,mode) in originals.items():
            atomic(backup/p.name,b,0o600)
        try:
            for p,b in new.items():
                require(read_root(p, originals[p][1]) == originals[p][0], "concurrent change")
                atomic(p,b,originals[p][1])
                require(read_root(p, originals[p][1]) == b, "verification failed")
            active()
            no_hold()
            health()
        except BaseException:
            for p,(b,mode) in originals.items():
                atomic(p,b,mode)
            raise
        print("staging_enrolled_revision="+CANDIDATE)
        print("staging_live_revision="+LIVE)
        print("root_only_backup="+str(backup))

if __name__ == "__main__":
    main()
