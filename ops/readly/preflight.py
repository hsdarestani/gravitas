"""Sample production for a Readly capacity decision without changing host state."""

import json
import os
import re
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path


def report(section, data):
    print(json.dumps({"section": section, "data": data}, sort_keys=True), flush=True)


def read_command(*args, timeout=12):
    try:
        result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.strip() if result.returncode == 0 else None


def cpu():
    fields = [int(field) for field in Path("/proc/stat").read_text().splitlines()[0].split()[1:9]]
    return sum(fields), fields[3], fields[4], fields[7]


def meminfo():
    selected = {"MemTotal", "MemAvailable", "SwapTotal", "SwapFree", "Dirty", "Writeback"}
    return {
        name: int(value.split()[0])
        for line in Path("/proc/meminfo").read_text().splitlines()
        for name, value in [line.split(":", 1)]
        if name in selected
    }


def pressure():
    return {
        name: path.read_text().splitlines() if path.exists() else None
        for name in ("cpu", "memory", "io")
        for path in [Path("/proc/pressure") / name]
    }


def disk(path):
    usage = os.statvfs(path)
    return {
        "total_bytes": usage.f_blocks * usage.f_frsize,
        "available_bytes": usage.f_bavail * usage.f_frsize,
        "total_inodes": usage.f_files,
        "available_inodes": usage.f_favail,
    }


def systemd():
    output = read_command(
        "systemctl", "list-units", "--all", "--type=service,timer", "--plain", "--no-legend",
        "--no-pager",
    )
    if output is None:
        return None
    units = []
    for line in output.splitlines():
        name, load, active, state, *_ = line.split()
        if re.search(
            r"gravitas|graviquest|workspace|pulsar|nextcloud|discourse|forum|openedx|lms|"
            r"worker|nginx|apache|caddy|postgres|docker|certbot|backup|monitor|prometheus|grafana",
            name, re.I,
        ) and load == "loaded":
            units.append([name, active, state])
    return units


def postgres():
    sql = """
        BEGIN READ ONLY;
        SET LOCAL statement_timeout = '3s';
        SELECT json_build_object(
            'server_major', current_setting('server_version_num')::integer / 10000,
            'max_connections', current_setting('max_connections')::integer,
            'reserved_connections', current_setting('superuser_reserved_connections')::integer,
            'client_connections', count(*) FILTER (WHERE backend_type = 'client backend'),
            'active_clients_excluding_probe', count(*) FILTER (
                WHERE backend_type = 'client backend' AND state = 'active' AND pid <> pg_backend_pid()
            ),
            'idle_in_transaction', count(*) FILTER (WHERE state LIKE 'idle in transaction%')
        )
        FROM pg_stat_activity;
        ROLLBACK;
    """
    output = read_command(
        "runuser", "-u", "postgres", "--", "psql", "-XqAt", "-h", "/var/run/postgresql",
        "-d", "postgres", "-v", "ON_ERROR_STOP=1", "-c", sql,
    )
    return json.loads(output) if output else None


def containers():
    config = read_command("docker", "ps", "-a", "--format", "{{.Names}}\t{{.State}}")
    if config is None:
        return None
    stats = read_command(
        "docker", "stats", "--no-stream",
        "--format", "{{.Name}}\t{{.CPUPerc}}\t{{.MemUsage}}\t{{.PIDs}}",
    )
    return {
        "state": [line.split("\t") for line in config.splitlines()],
        "resource_samples": [line.split("\t") for line in stats.splitlines()] if stats else [],
    }


def certificate(host):
    path = Path("/etc/letsencrypt/live") / host / "fullchain.pem"
    if not path.is_file():
        return None
    return read_command("openssl", "x509", "-in", str(path), "-noout", "-enddate")


def endpoint(url):
    return read_command("curl", "--max-time", "8", "-sS", "-o", "/dev/null", "-w", "%{http_code}", url)


def main():
    report("host", {
        "utc": datetime.now(timezone.utc).isoformat(),
        "architecture": os.uname().machine,
        "logical_cpu_count": os.cpu_count(),
        "load_average": os.getloadavg(),
        "filesystems": {
            path: disk(path)
            for path in ("/", "/var/lib/docker", "/var/lib/postgresql", "/var/lib/readly", "/var/backups")
            if Path(path).exists()
        },
        "services": systemd(),
        "certificates": {
            host: certificate(host)
            for host in ("graviquest.com", "forum.graviquest.com", "readly.graviquest.com")
        },
    })
    report("container_baseline", containers())
    report("https_baseline", {
        url: endpoint(url)
        for url in (
            "https://graviquest.com/",
            "https://graviquest.com/api/health/",
            "https://forum.graviquest.com/srv/status",
            "https://readly.graviquest.com/",
        )
    })

    before = cpu()
    for _ in range(6):
        time.sleep(30)
        after = cpu()
        total, idle, wait, steal = (now - old for now, old in zip(after, before))
        percentage = lambda ticks: round(100 * ticks / total, 2)
        report("sample", {
            "utc": datetime.now(timezone.utc).isoformat(),
            "cpu_busy_percent": percentage(total - idle - wait - steal),
            "io_wait_percent": percentage(wait),
            "steal_percent": percentage(steal),
            "memory_kib": meminfo(),
            "pressure": pressure(),
            "postgres": postgres(),
        })
        before = after
    report("container_end", containers())


if __name__ == "__main__":
    main()
