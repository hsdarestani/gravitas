"""Readly-only encrypted capture and delivery. No production recovery key."""
import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import ssl
import subprocess
import tempfile
import urllib.request
import uuid

ROOT = Path("/var/lib/readly-pilot")
ETC = Path("/etc/readly-pilot")
SPOOL = ROOT / "backups"
AGE = Path("/opt/readly-pilot/age")
CHUNK = 20 * 1024**2


def run(*args, **kw):
    return subprocess.run(args, check=True, timeout=600, **kw)


def own():
    if (ROOT / "created-by").read_text() != "readly-pilot-v1\n" or (ETC / "created-by").read_text() != "readly-pilot-v1\n":
        raise ValueError("ownership marker mismatch")


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def credentials():
    config = json.loads((ETC / "delivery.json").read_text())
    token, chat = config["token"], config["chat_id"]
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token) or not re.fullmatch(r"-100[0-9]+", chat):
        raise ValueError("invalid destination")
    return token, chat


def telegram(method, fields, name=None, data=None):
    token, chat = credentials()
    fields = {"chat_id": chat, **fields}
    boundary = uuid.uuid4().hex
    body = b"".join(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode()
                    for k, v in fields.items())
    if name is not None:
        if not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
            raise ValueError("unsafe filename")
        body += (f'--{boundary}\r\nContent-Disposition: form-data; name="document"; filename="{name}"\r\n'
                 'Content-Type: application/octet-stream\r\n\r\n').encode() + data + b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    request = urllib.request.Request("https://api.telegram.org/bot" + token + "/" + method,
        data=body, headers={"Content-Type": "multipart/form-data; boundary=" + boundary})
    with urllib.request.urlopen(request, timeout=120, context=ssl.create_default_context()) as response:
        result = json.load(response)
    if not result.get("ok") or str(result["result"]["chat"]["id"]) != chat:
        raise ValueError("delivery destination not confirmed")
    if name is not None and result["result"]["document"]["file_size"] != len(data):
        raise ValueError("delivery size mismatch")
    return result["result"]["message_id"]


def alert():
    telegram("sendMessage", {"text": "Readly pilot backup or health check failed. Inspect the dedicated Readly production service."})


def atomic_json(path, payload):
    temp = path.with_suffix(".tmp")
    with temp.open("w") as f:
        json.dump(payload, f, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    temp.replace(path)


def deliver(path):
    receipt = path.with_suffix(".receipt.json")
    total = path.stat().st_size
    checksum = sha(path)
    state = json.loads(receipt.read_text()) if receipt.exists() else {
        "name": path.name, "sha256": checksum, "size": total, "parts": [], "complete": False}
    if state["sha256"] != checksum or state["size"] != total:
        raise ValueError("archive changed")
    if state["complete"]:
        return
    with path.open("rb") as f:
        number = 0
        while data := f.read(CHUNK):
            number += 1
            name = f"{path.name}.part{number:06d}"
            part = {"name": name, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
            if len(state["parts"]) >= number:
                assert all(state["parts"][number-1][k] == value for k, value in part.items())
                continue
            part["receipt"] = telegram("sendDocument", {}, name, data)
            state["parts"].append(part)
            atomic_json(receipt, state)
    manifest = json.dumps(state, sort_keys=True).encode()
    state["manifest_receipt"] = telegram("sendDocument", {}, path.name + ".manifest.json", manifest)
    state["complete"] = True
    atomic_json(receipt, state)
    print("READLY_DELIVERY_CONFIRMED sha256=" + checksum, flush=True)


def snapshot():
    own()
    SPOOL.mkdir(mode=0o700, exist_ok=True)
    recipient = (ETC / "backup-recipient").read_text().strip()
    if not re.fullmatch(r"age1(?:pq1)?[a-z0-9]{58,4096}", recipient):
        raise ValueError("invalid backup recipient")
    run(str(AGE), "-r", recipient, input=b"preflight", stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    credentials()  # Fail closed before stopping a writer.
    if shutil.disk_usage(ROOT).free < 20 * 1024**3:
        raise ValueError("backup space below safety floor")
    timestamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output = SPOOL / ("readly-production_" + timestamp + ".tar.age")
    with tempfile.TemporaryDirectory(dir=ROOT, prefix=".capture-") as scratch:
        tmp = Path(scratch)
        dump = tmp / "postgres.dump"
        run("systemctl", "stop", "readly-pilot-web.service")
        try:
            # No writers are running. Both data sources are now at one point in time.
            with dump.open("wb") as f:
                run("docker", "exec", "readly-pilot-db", "pg_dump", "-U", "readly_admin", "-Fc", "-d", "readly", stdout=f)
            with dump.open("rb") as f:
                run("docker", "exec", "-i", "readly-pilot-db", "pg_restore", "--list", stdin=f, stdout=subprocess.DEVNULL)
            data = tmp / "documents.tar"
            run("tar", "-C", str(ROOT / "data"), "-cf", str(data), "documents")
            files = ("postgres.dump", "documents.tar", "web.env", "db.env", "release.json", "release-SHA256SUMS", "postgres-image")
            for name in files[2:]:
                shutil.copyfile(ETC / name, tmp / name)
            (tmp / "manifest.json").write_text(json.dumps({
                "format": "readly-backup-v1", "utc": timestamp,
                "files": {name: sha(tmp / name) for name in files}}, sort_keys=True))
            # Pipe to encryption without writing an unencrypted combined archive.
            pending = output.with_suffix(".pending")
            tar = subprocess.Popen(["tar", "-C", str(tmp), "-cf", "-", *files, "manifest.json"], stdout=subprocess.PIPE)
            try:
                run(str(AGE), "-r", recipient, "-o", str(pending), stdin=tar.stdout)
                tar.stdout.close()
                if tar.wait(timeout=600):
                    raise ValueError("capture tar failed")
                with pending.open("rb") as f:
                    if f.readline() != b"age-encryption.org/v1\n":
                        raise ValueError("unexpected ciphertext")
                    os.fsync(f.fileno())
                pending.rename(output)
            finally:
                if tar.poll() is None:
                    tar.kill()
                    tar.wait()
                if pending.exists():
                    pending.unlink()
        finally:
            run("systemctl", "start", "readly-pilot-web.service")
    for path in sorted(SPOOL.glob("readly-production_*.tar.age")):
        deliver(path)
    # Retain the latest three confirmed local copies. Never delete undelivered data.
    confirmed = []
    for path in sorted(SPOOL.glob("readly-production_*.tar.age")):
        receipt = path.with_suffix(".receipt.json")
        if receipt.exists():
            state = json.loads(receipt.read_text())
            if state["complete"] and state["sha256"] == sha(path):
                confirmed.append((path, receipt))
    for path, receipt in confirmed[:-3]:
        path.unlink()
        receipt.unlink()
    print("READLY_BACKUP_SHA256=" + sha(output))


def verify():
    own()
    fresh = []
    for path in SPOOL.glob("readly-production_*.tar.age"):
        receipt = path.with_suffix(".receipt.json")
        if not receipt.exists():
            continue
        record = json.loads(receipt.read_text())
        if record.get("complete") and record.get("manifest_receipt", 0) > 0 and record["sha256"] == sha(path):
            if datetime.datetime.now().timestamp() - path.stat().st_mtime < 6 * 3600:
                fresh.append(path)
    if not fresh:
        raise ValueError("no recent verified backup delivery")
    print("READLY_RECENT_DELIVERY_SHA256=" + sha(max(fresh, key=lambda p: p.stat().st_mtime)))


if __name__ == "__main__":
    import sys
    os.umask(0o077)
    mode = sys.argv[1]
    try:
        own()
        if mode == "alert":
            alert()
        elif mode == "verify":
            verify()
        elif mode == "capture":
            with open("/run/lock/readly-pilot.lock", "a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                snapshot()
        else:
            raise ValueError("invalid operation")
    except Exception as e:
        # Never print the exception string (URLs, headers and driver errors may contain secrets).
        print("READLY_BACKUP_FAILED:" + type(e).__name__, flush=True)
        raise SystemExit(1)
