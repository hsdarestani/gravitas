"""Offline regression tests for the owner-only cutover; no real service or secret is accessed."""
import hashlib
import os
from pathlib import Path
import pwd
import shutil
import subprocess
import sys
import tempfile
import textwrap
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/install-staging-self-service-once.yml"
OLD = "#!/bin/bash\nset -euo pipefail\nroot=/var/lib/readly-pilot\netc=/etc/readly-pilot\n[[ \"$(cat \"$root/created-by\")\" == readly-pilot-v1 ]]\n[[ \"$(cat \"$etc/created-by\")\" == readly-pilot-v1 ]]\nmountpoint -q \"$root/data\"\n# Avoid probing midway through a Readly infrastructure change.\nexec 9>/run/lock/readly-pilot.lock\nflock -n 9 || exit 0\nport=$(cat \"$etc/loopback-port\")\n[[ \"$port\" =~ ^1808[1-9]$ ]]\nsystemctl is-active --quiet readly-pilot-db.service\nsystemctl is-active --quiet readly-pilot-web.service\ncurl -fsS --max-time 8 -H 'Host: readly.graviquest.com' \"http://127.0.0.1:$port/healthz\"\ncurl -fsS --max-time 8 -H 'Host: readly.graviquest.com' \"http://127.0.0.1:$port/readyz\"\ndocker exec readly-pilot-db pg_isready -h 127.0.0.1 -U readly_admin -d postgres\ndocker inspect -f '{{.HostConfig.Memory}} {{.HostConfig.MemorySwap}} {{.HostConfig.NanoCpus}} {{.State.OOMKilled}}' readly-pilot-web | grep -Fx '536870912 536870912 1000000000 false'\ndocker stats --no-stream --format '{{.Name}} {{.CPUPerc}} {{.MemUsage}}' readly-pilot-web readly-pilot-db\n(( $(df --output=avail -B1 \"$root/data\" | tail -1) > 536870912 ))\n(( $(df --output=avail -B1 \"$root\" | tail -1) > 20 * 1024**3 ))\nawk '/^SwapFree:/ {if($2 < 786432) exit 1}' /proc/meminfo\nif [[ -e \"$etc/active\" ]]; then\n  curl -fsS --max-time 8 https://readly.graviquest.com/healthz\n  openssl x509 -in /etc/letsencrypt/live/readly.graviquest.com/fullchain.pem -noout -checkend 1209600\n  if [[ -f /var/log/nginx/readly-pilot-access.log ]]; then\n    # Bounded recent request error sample; do not log document paths or IPs.\n    tail -n 200 /var/log/nginx/readly-pilot-access.log | awk '$9 ~ /^5[0-9][0-9]$/ {n++} END{print \"recent_5xx=\" n+0; if(n>20) exit 1}'\n  fi\nfi\necho READLY_HEALTH_OK\n"
NEW = "#!/bin/bash\nset -euo pipefail\nroot=/var/lib/readly-pilot\netc=/etc/readly-pilot\n[[ \"$(cat \"$root/created-by\")\" == readly-pilot-v1 ]]\n[[ \"$(cat \"$etc/created-by\")\" == readly-pilot-v1 ]]\nmountpoint -q \"$root/data\"\n# Avoid probing midway through a Readly infrastructure change.\nexec 9>/run/lock/readly-pilot.lock\nflock -n 9 || exit 0\nport=$(cat \"$etc/loopback-port\")\n[[ \"$port\" =~ ^1808[1-9]$ ]]\nsystemctl is-active --quiet readly-pilot-db.service\nsystemctl is-active --quiet readly-pilot-web.service\nsystemctl is-active --quiet readly-pilot-health.timer\nsystemctl is-active --quiet certbot.timer\ncurl -fsS --max-time 8 -H 'Host: readly.graviquest.com' \"http://127.0.0.1:$port/healthz\"\ncurl -fsS --max-time 8 -H 'Host: readly.graviquest.com' \"http://127.0.0.1:$port/readyz\"\ndocker exec readly-pilot-db pg_isready -h 127.0.0.1 -U readly_admin -d postgres\ndocker inspect -f '{{.HostConfig.Memory}} {{.HostConfig.MemorySwap}} {{.HostConfig.NanoCpus}} {{.State.OOMKilled}}' readly-pilot-web | grep -Fx '536870912 536870912 1000000000 false'\ndocker inspect -f '{{.HostConfig.Memory}} {{.HostConfig.MemorySwap}} {{.HostConfig.NanoCpus}} {{.State.OOMKilled}}' readly-pilot-db | grep -Fx '402653184 402653184 500000000 false'\ndocker stats --no-stream --format '{{.Name}} {{.CPUPerc}} {{.MemUsage}}' readly-pilot-web readly-pilot-db\ndf -h --output=target,size,used,avail,pcent \"$root/data\" \"$root\"\nawk '/^(MemTotal|MemAvailable|SwapTotal|SwapFree):/ {print}' /proc/meminfo\n(( $(df --output=avail -B1 \"$root/data\" | tail -1) > 536870912 ))\n(( $(df --output=avail -B1 \"$root\" | tail -1) > 20 * 1024**3 ))\nawk '/^SwapFree:/ {if($2 < 786432) exit 1}' /proc/meminfo\nif [[ -e \"$etc/active\" ]]; then\n  curl -fsS --max-time 8 https://readly.graviquest.com/healthz\n  openssl x509 -in /etc/letsencrypt/live/readly.graviquest.com/fullchain.pem -noout -enddate -checkend 1209600\n  if [[ -f /var/log/nginx/readly-pilot-access.log ]]; then\n    # Bounded recent request error sample; do not log document paths or IPs.\n    tail -n 200 /var/log/nginx/readly-pilot-access.log | awk '$9 ~ /^5[0-9][0-9]$/ {n++} END{print \"recent_5xx=\" n+0; if(n>20) exit 1}'\n  fi\nfi\necho READLY_HEALTH_OK\n"
OLD_SHA = "979c6f22bea0d91c369ce4851fb3fbbcdb5dd0b39583601940edc5638a75f3a3"
NEW_SHA = "7eaa234187e05724995a5c63b19f9f6da188d534f9d00a760bb29fc6a13e9c61"


def status(script, args=(), env=None):
    return subprocess.run(["bash", "-eu", "-o", "pipefail", "-c", script, "test", *args],
                          text=True, capture_output=True, env=env)


class CutoverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = WORKFLOW.read_text()
        start = cls.workflow.index("          # BEGIN READLY NONMUTATING CHECKS")
        end = cls.workflow.index("          # END READLY NONMUTATING CHECKS", start)
        cls.readly = textwrap.dedent(cls.workflow[start:end])
        start = cls.workflow.index("          # Refuse unexpected reuse of the legacy public key")
        start = cls.workflow.index("\n", cls.workflow.index("<<'PY'", start)) + 1
        end = cls.workflow.index("\n          PY\n", start)
        cls.revocation = textwrap.dedent(cls.workflow[start:end])

    def test_exact_previous_failure_reproduced(self):
        self.assertEqual(hashlib.sha256(OLD.encode()).hexdigest(), OLD_SHA)
        self.assertEqual(hashlib.sha256(NEW.encode()).hexdigest(), NEW_SHA)
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "health.sh"
            p.write_text(OLD)
            previous = 'test "$(sha256sum "$1" | cut -d\' \' -f1)" = "$2"'
            self.assertEqual(status(previous, (str(p), NEW_SHA)).returncode, 1)
            self.assertEqual(status(previous, (str(p), OLD_SHA)).returncode, 0)
            p.write_text(NEW)
            self.assertEqual(status(previous, (str(p), NEW_SHA)).returncode, 0)

    def simulate(self, content, scenario="healthy"):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for name in ("opt/readly-pilot", "var/lib/readly-pilot/data", "etc/readly-pilot",
                         "etc/letsencrypt/live/readly.graviquest.com", "var/log/nginx", "proc"):
                (root / name).mkdir(parents=True, exist_ok=True)
            (root / "opt/readly-pilot/health.sh").write_text(content)
            (root / "var/lib/readly-pilot/created-by").write_text("readly-pilot-v1")
            (root / "etc/readly-pilot/created-by").write_text("readly-pilot-v1")
            (root / "etc/readly-pilot/loopback-port").write_text("18081")
            (root / "etc/readly-pilot/active").touch()
            (root / "var/log/nginx/readly-pilot-access.log").write_text("")
            (root / "proc/meminfo").write_text("SwapFree: 180 kB\n" if scenario in ("swap_low", "swap_fail", "swap_and_cert") else "SwapFree: 1048576 kB\n")
            body = self.readly
            for prefix in ("/opt/readly-pilot", "/var/lib/readly-pilot", "/etc/readly-pilot",
                           "/etc/letsencrypt", "/var/log/nginx", "/proc/meminfo"):
                body = body.replace(prefix, d + prefix)
            mocks = r'''

scenario=$1
repair_swap_capacity() {
  echo "repair invoked"
  if [[ "$scenario" = swap_fail ]]; then return 1; fi
  printf 'SwapFree: 2097152 kB\n' > "$TEST_MEMINFO"
}
stat() { printf '0:700\n'; }
systemctl() { if [[ "$1" = show ]]; then echo oneshot; elif [[ "$scenario" = timer && "$*" = *readly-pilot-health.timer* ]]; then return 3; fi; }
mountpoint() { [[ "$scenario" != mount ]]; }
curl() { if [[ "$scenario" = readiness && "$*" = */readyz* ]]; then return 22; fi; }
docker() {
  if [[ "$1" = inspect ]]; then
    if [[ "${*: -1}" = readly-pilot-web ]]; then
      if [[ "$scenario" = oom ]]; then echo '536870912 536870912 1000000000 true'; else echo '536870912 536870912 1000000000 false'; fi
    else echo '402653184 402653184 500000000 false'; fi
  elif [[ "$1" = exec && "$scenario" = database ]]; then return 1; fi
}
df() {
  if [[ "${*: -1}" = */data ]]; then
    if [[ "$scenario" = data_disk ]]; then echo 100; else echo 1073741824; fi
  elif [[ "$scenario" = host_disk ]]; then echo 10737418240; else echo 32212254720; fi
}
openssl() { [[ "$scenario" != cert && "$scenario" != swap_and_cert ]]; }
timeout() {
  if [[ "$scenario" = monitor_fail ]]; then return 42; fi
  if [[ "$scenario" != monitor_missing ]]; then echo READLY_HEALTH_OK; fi
}
sleep() { :; }
'''
            return status(mocks + "\n" + body, (scenario,), env={**os.environ, "TEST_MEMINFO": str(root / "proc/meminfo")})

    def test_known_provision_and_refresh_generations(self):
        for content in (OLD, NEW):
            with self.subTest(digest=hashlib.sha256(content.encode()).hexdigest()):
                r = self.simulate(content)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn("installed monitor returned explicit READLY_HEALTH_OK", r.stdout)

    def test_unknown_version_fails_closed(self):
        r = self.simulate("not a reviewed monitor")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("unknown installed monitor digest", r.stderr)

    def test_each_genuine_readly_failure_is_named_and_blocks_cutover(self):
        for scenario, label in [
            ("timer", "monitor scheduled timer active"),
            ("mount", "dedicated storage mounted"),
            ("readiness", "local /readyz"),
            ("database", "database readiness"),
            ("oom", "web container resource limits and OOM status"),
            ("data_disk", "dedicated disk free"),
            ("host_disk", "shared host disk free"),
            ("cert", "certificate valid"),
            ("monitor_fail", "installed monitoring script"),
            ("monitor_missing", "installed monitor returned explicit READLY_HEALTH_OK"),
        ]:
            with self.subTest(scenario=scenario):
                r = self.simulate(OLD, scenario)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn(label, r.stderr)

    def test_swap_repair_runs_only_after_other_checks_and_threshold_stays_strict(self):
        for scenario, succeeds, invokes in [
            ("healthy", True, False), ("swap_low", True, True),
            ("swap_fail", False, True), ("swap_and_cert", False, False),
        ]:
            with self.subTest(scenario=scenario):
                r = self.simulate(OLD, scenario)
                self.assertEqual(r.returncode == 0, succeeds, r.stdout + r.stderr)
                self.assertEqual("repair invoked" in r.stdout, invokes, r.stdout + r.stderr)
        self.assertIn("swap free >= 768 MiB", self.readly)

    def key_fixture(self, scenario):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            homes = []
            for name, lines in [
                ("admin", "ssh-ed25519 OLD old\nssh-ed25519 MAINT gq-credential-rotation\nssh-ed25519 OTHER retained\nrestrict ssh-ed25519 ROOTNEW gq-root-recovery\n"),
                ("prod", "ssh-ed25519 OLD old\nssh-ed25519 PROD gq-credential-rotation\n"),
            ]:
                p = root / name / ".ssh/authorized_keys"
                p.parent.mkdir(parents=True)
                if scenario == "missing_replacement" and name == "prod":
                    lines = "ssh-ed25519 OLD old\nssh-ed25519 OTHER retained\n"
                p.write_text(lines)
                homes.append(SimpleNamespace(pw_name=name, pw_dir=str(p.parent.parent), pw_uid=os.getuid(), pw_gid=os.getgid()))
            if scenario != "stale_approval":
                p = root / "root" / ".ssh/authorized_keys"
                p.parent.mkdir(parents=True)
                root_key = "restrict ssh-ed25519 ROOTNEW gq-root-recovery\n"
                if scenario == "approved_extra_no_recovery":
                    root_key = ""
                elif scenario == "wrong_root_key":
                    root_key = "restrict ssh-ed25519 WRONG gq-root-recovery\n"
                p.write_text("ssh-ed25519 OLD old\n" + root_key)
                homes.append(SimpleNamespace(pw_name="root", pw_dir=str(p.parent.parent), pw_uid=0, pw_gid=0))
            if scenario == "unexpected":
                p = root / "third" / ".ssh/authorized_keys"
                p.parent.mkdir(parents=True)
                p.write_text("ssh-ed25519 OLD old\nssh-ed25519 OTHER retained\n")
                homes.append(SimpleNamespace(pw_name="third", pw_dir=str(p.parent.parent), pw_uid=os.getuid(), pw_gid=os.getgid()))
            before = {p: p.read_bytes() for p in root.glob("*/.ssh/authorized_keys")}
            make_temp = tempfile.mkdtemp
            script = self.revocation.replace("Path('/root')", f"Path({str(root / 'root')!r})")
            with patch.object(pwd, "getpwall", return_value=homes), patch.object(sys, "argv", ["test", "admin", "prod", "OLD", "MAINT", "root", "ROOTNEW"]), patch.object(tempfile, "mkdtemp", side_effect=lambda **kw: make_temp(prefix=kw["prefix"], dir=d)), patch.object(os, "chown"):
                if scenario == "valid":
                    exec(compile(script, "revocation-fixture.py", "exec"), {})
                    for p in before:
                        self.assertNotIn(" OLD ", p.read_text())
                    self.assertIn(" MAINT ", (root / "admin/.ssh/authorized_keys").read_text())
                    self.assertIn(" PROD ", (root / "prod/.ssh/authorized_keys").read_text())
                    self.assertIn(" OTHER ", (root / "admin/.ssh/authorized_keys").read_text())
                    self.assertIn("restrict ssh-ed25519 ROOTNEW gq-root-recovery", (root / "root/.ssh/authorized_keys").read_text())
                else:
                    with self.assertRaises(AssertionError):
                        exec(compile(script, "revocation-fixture.py", "exec"), {})
                    self.assertEqual(before, {p: p.read_bytes() for p in before})

    def test_revocation_removes_only_original_key(self):
        self.key_fixture("valid")

    def test_revocation_preserves_all_files_when_replacement_missing_or_unknown_account(self):
        for scenario in ("missing_replacement", "unexpected", "approved_extra_no_recovery", "wrong_root_key", "stale_approval"):
            with self.subTest(scenario=scenario):
                self.key_fixture(scenario)

    def test_root_recovery_install_is_additive_idempotent_and_rejects_conflict(self):
        start = self.workflow.index("          # BEGIN ROOT RECOVERY INSTALL")
        start = self.workflow.index("\n", self.workflow.index("<<'PY'", start)) + 1
        end = self.workflow.index("\n          PY\n", start)
        source = textwrap.dedent(self.workflow[start:end])
        for conflict in (False, True):
            with self.subTest(conflict=conflict), tempfile.TemporaryDirectory() as d:
                home = Path(d) / "root"
                ahome = Path(d) / "admin"
                path = home / ".ssh/authorized_keys"
                apath = ahome / ".ssh/authorized_keys"
                for p in (path, apath):
                    p.parent.mkdir(parents=True, mode=0o700)
                    p.parent.parent.chmod(0o700)
                original = 'command="echo restricted" ssh-ed25519 OLD legacy\n'
                admin_original = "ssh-ed25519 OLD legacy\nssh-ed25519 MAINT gq-credential-rotation\n"
                if conflict:
                    original += "restrict ssh-ed25519 WRONG gq-root-recovery\n"
                path.write_text(original)
                apath.write_text(admin_original)
                path.chmod(0o600)
                apath.chmod(0o600)
                entries = {"root": SimpleNamespace(pw_uid=0, pw_gid=0, pw_dir=str(home)),
                           "admin": SimpleNamespace(pw_uid=0, pw_gid=0, pw_dir=str(ahome))}
                script = source.replace("'/root'", repr(str(home)))
                original_stat = Path.stat
                def root_stat(p, *args, **kwargs):
                    result = original_stat(p, *args, **kwargs)
                    fields = list(result)
                    fields[4] = 0
                    return os.stat_result(fields)
                with patch.object(pwd, "getpwnam", side_effect=lambda n: entries[n]), patch.object(sys, "argv", ["test", "OLD", "ROOTNEW", "admin", "MAINT"]), patch.object(Path, "stat", root_stat), patch.object(os, "chown"):
                    if conflict:
                        with self.assertRaises(AssertionError):
                            exec(compile(script, "root-fixture.py", "exec"), {})
                        self.assertEqual(path.read_text(), original)
                        self.assertEqual(apath.read_text(), admin_original)
                    else:
                        exec(compile(script, "root-fixture.py", "exec"), {})
                        expected = original + 'restrict,command="echo restricted" ssh-ed25519 ROOTNEW gq-root-recovery\n'
                        expected_admin = admin_original + "restrict ssh-ed25519 ROOTNEW gq-root-recovery\n"
                        self.assertEqual(path.read_text(), expected)
                        self.assertEqual(apath.read_text(), expected_admin)
                        exec(compile(script, "root-fixture.py", "exec"), {})
                        self.assertEqual(path.read_text(), expected)
                        self.assertEqual(apath.read_text(), expected_admin)

    def test_second_swap_extension_requires_verified_existing_managed_area(self):
        start = self.workflow.index("# BEGIN SWAP CAPACITY REPAIR")
        end = self.workflow.index("# END SWAP CAPACITY REPAIR", start)
        repair = self.workflow[start:end]
        for marker in ('initial_swap=/var/lib/gravitas-maintenance.swap',
                       'swap_path=/var/lib/gravitas-maintenance-extra.swap',
                       'size_bytes=8589934592', 'reserve_bytes=21474836480',
                       '0:600:2147483648', 'count=8192', 'test "$swap_after" -ge "$min_kib"'):
            self.assertIn(marker, repair)
        self.assertLess(repair.index('grep -Fx "$initial_swap"'), repair.index('dd if=/dev/zero'))
        self.assertLess(repair.index('valid == 1'), repair.index('dd if=/dev/zero'))
        self.assertNotIn('swapoff "$', repair)

    def test_cutover_order_and_shared_exclusion(self):
        s = self.workflow
        markers = [
            "Verify live public service endpoints before credential cutover",
            "Verify the original managed Staging recovery identity",
            "Verify the already prepared reviewed Staging runtime",
            'cmp "$d/expected" "$d/global"',
            "Both original administrator access and replacement maintenance access verified",
            "Root recovery key enrolled; original root key preserved.",
            "Independent restricted root recovery authenticated",
            "BEGIN READLY NONMUTATING CHECKS",
            "Staging operator patch, sudoers syntax, recovery receipt, key separation",
            "backup = Path(tempfile.mkdtemp",
            "Replacement maintenance access verified; original administrative key rejected",
            'for name in "',
            "gh secret delete",
            "Install only the root-reviewed restricted staging operator",
            "Wait for the validated PR merge and attest its identical Staging runtime",
        ]
        pos = -1
        for marker in markers:
            pos = s.index(marker, pos + 1)
        self.assertIn("group: gravitas-production", s)
        self.assertIn("environment:\n      name: workspace-staging", s)
        self.assertNotIn("environment: workspace-production", s)


if __name__ == "__main__":
    unittest.main()
