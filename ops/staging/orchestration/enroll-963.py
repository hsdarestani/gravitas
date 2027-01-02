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

LIVE = "703959e55d4acd730d83a96215ea09a41ca12832"
CANDIDATE = "2ead50d656c1de07f38f5dba4ef30909f6f657aa"
CONFIG = Path("/etc/gravitas-workspace-staging")
OPERATOR = Path("/usr/local/lib/gravitas-staging")
SERVICE = "gravitas-workspace-staging.service"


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
    with tempfile.NamedTemporaryFile(dir=p.parent, prefix=".enroll-963-", delete=False) as f:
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
    for host in ("staging.graviquest.com",):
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
    require(receipt.get("revision") == LIVE and receipt.get("status") == "healthy" and str(receipt.get("run_id")) == "53261667510", "unknown staging deployment receipt")

def main():
    require(os.geteuid() == 0, "root only")
    run, payload = sys.argv[1:]
    require(re.fullmatch(r"[1-9][0-9]{0,19}", run), "invalid run")
    d = json.loads(base64.b64decode(payload, validate=True))
    require(set(d) == {"old", "new"} and all(set(m) == PATHS and all(SHA.fullmatch(x) for x in m.values()) for m in d.values()), "invalid manifest")
    require({k for k in PATHS if d["old"][k] != d["new"][k]} == {"ops"}, "unexpected scope")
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
        require(digest(read_root(gate, 0o644)) in {NEW, "5c256fe2a110b451bfebd467ec3f21c3346ab783e7d646b6e85c8271c62e202b"}, "unknown gate")
        require(read_root(workflow, 0o600).decode().strip() == "f8979a2e0b379fcb31602f76fc7b4d08662bf5e9", "workflow changed")
        helper = OPERATOR / "public_pages.py"
        originals = {helper: (read_root(helper, 0o644), 0o644), manifest: (read_root(manifest, 0o600), 0o600)}
        require(originals[manifest][0] == (json.dumps(d["old"], sort_keys=True)+"\n").encode(), "unexpected prior manifest")
        before = originals[helper][0]
        # Protected run 51969328501 (#812) installed the isolated Forum renderer
        # from fcb2c3af9c4d88d29077c0d8ad7a54c34235ffcb, not the application copy.
        installed = digest(before)
        print(f"staging_public_pages_before_sha256={installed} bytes={len(before)}", flush=True)
        require(installed == "c5f46fb4b57d5cc49ee2d2d928d9538f104604dc747aef1e780504f5ad7d33ac", "unexpected installed helper")
        require(before.count(b'<aside aria-label="Environment"') == 1, "unexpected banner count")
        after = before.replace(b'<aside aria-label="Environment"', b'<aside class="gq-environment-banner" aria-label="Environment"', 1)
        require(digest(after) == "6398f81a9a7ecbbb7e5821a240e4e9536fe168879ccf36458a532dcfbd3515f9", "unexpected helper result")
        compile(after, str(helper), "exec")
        new = {helper: after, manifest: (json.dumps(d["new"], sort_keys=True)+"\n").encode()}
        backup = Path(tempfile.mkdtemp(prefix="integration-enrollment-963-"+run+"-", dir=CONFIG))
        for p,(b,mode) in originals.items():
            atomic(backup/p.name,b,0o600)
            require(read_root(backup/p.name, 0o600) == b, "backup verification failed")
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
        print("staging_public_pages_after_sha256="+digest(after))
        print("staging_enrolled_revision="+CANDIDATE)
        print("staging_live_revision="+LIVE)
        print("root_only_backup="+str(backup))

if __name__ == "__main__":
    main()
