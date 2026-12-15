"""Read-only, bounded deployment dependency inventory; no credential contents."""
import json
import os
from pathlib import Path
import shutil
import subprocess


def cmd(*args):
    result = subprocess.run(args, capture_output=True, text=True, timeout=15)
    return result.stdout.strip() if result.returncode == 0 else None


def main():
    tools = {name: shutil.which(name) is not None for name in
             ("docker", "nginx", "certbot", "age", "openssl", "mkfs.ext4", "fallocate",
              "systemctl", "flock", "pg_dump", "pg_restore")}
    # Detect Readly-specific conflicts without showing unrelated nginx directives.
    hosts = []
    config = cmd("nginx", "-T")
    if config is not None:
        filename = ""
        for line in config.splitlines():
            if line.startswith("# configuration file "):
                filename = line.removeprefix("# configuration file ").removesuffix(":")
            if line.strip().startswith("server_name ") and "readly.graviquest.com" in line:
                hosts.append(filename)
    ports = cmd("ss", "-H", "-ltn")
    port_free = ports is not None and not any(
        len(line.split()) >= 4 and line.split()[3].endswith(":18081") for line in ports.splitlines())
    print(json.dumps({
        "tools": tools,
        "docker_version": cmd("docker", "version", "--format", "{{.Server.Version}}"),
        "nginx_valid": config is not None,
        "readly_existing_vhosts": sorted(set(hosts)),
        "readly_port_18081_free": port_free,
        "readly_volume_present": Path("/var/lib/readly-pilot").exists(),
        "readly_cert_present": Path("/etc/letsencrypt/live/readly.graviquest.com/fullchain.pem").is_file(),
        "certbot_timer_active": cmd("systemctl", "is-active", "certbot.timer") == "active",
        "smarbiz_backup_install_present": Path("/opt/smarbiz-backup").is_dir(),
        "smarbiz_delivery_config_present": Path("/opt/smarbiz-backup/telegram.json").is_file(),
        "root_available_bytes": os.statvfs("/").f_bavail * os.statvfs("/").f_frsize,
    }, sort_keys=True))


if __name__ == "__main__":
    main()
