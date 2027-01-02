"""Manage the Staging-only static content pointer without reloading Nginx."""

import os
from pathlib import Path
import re
import sys
import tempfile

BASE = Path("/opt/gravitas-workspace-staging")
POINTER = BASE / "public-current"
DOMAIN = "staging.graviquest.com"
ROOT_UID = 0
RELEASE_SOURCE = re.compile(r"/opt/gravitas-workspace-staging/releases/[0-9a-f]{40}/source")


def rewrite(text, old, new):
    """Replace the reviewed Staging docroot and any release-local aliases."""
    names = re.findall(r"(?m)^[ \t]*server_name[ \t]+([^;]+);", text)
    if not names or any(name.strip() != DOMAIN for name in names):
        raise ValueError("not a Staging-only virtual host")
    root = f"    root {old};"
    if text.count(root) != 1:
        raise ValueError("expected exactly one matching Staging root")
    updated = text.replace(root, f"    root {new};", 1)
    alias = re.compile(r"\balias[ \t]+" + re.escape(str(old)) + r"(?=/|[;\s])")
    updated = alias.sub(lambda match: match.group().replace(str(old), str(new)), updated)
    if str(old) in updated:
        raise ValueError("unexpected reference to the old Staging content root")
    if new == POINTER and RELEASE_SOURCE.search(updated):
        raise ValueError("Staging ingress still references a pinned release path")
    return updated


def validate_source(source):
    if not RELEASE_SOURCE.fullmatch(str(source)):
        raise ValueError("invalid Staging release source")
    if source.resolve(strict=True) != source or not source.is_dir() or source.stat().st_uid != ROOT_UID:
        raise ValueError("unsafe Staging release source")


def validate_parent():
    if BASE.resolve(strict=True) != BASE or BASE.stat().st_uid != ROOT_UID or BASE.stat().st_mode & 0o022:
        raise ValueError("unsafe Staging release directory")


def point(source):
    validate_parent()
    validate_source(source)
    if POINTER.exists() or POINTER.is_symlink():
        if not POINTER.is_symlink() or POINTER.lstat().st_uid != ROOT_UID:
            raise ValueError("refusing to overwrite an unmanaged Staging content pointer")
    with tempfile.TemporaryDirectory(prefix=".public-switch-", dir=BASE) as folder:
        replacement = Path(folder) / "link"
        replacement.symlink_to(source)
        os.replace(replacement, POINTER)


def verify(site, source):
    validate_parent()
    validate_source(source)
    if not POINTER.is_symlink() or POINTER.lstat().st_uid != ROOT_UID or POINTER.resolve(strict=True) != source:
        raise ValueError("Staging content pointer differs from the active release")
    rewrite(site.read_text(), POINTER, source)


def main():
    action, *arguments = sys.argv[1:]
    if action == "point":
        source, = map(Path, arguments)
        point(source)
    elif action == "verify":
        site, source = map(Path, arguments)
        verify(site, source)
    elif action in {"normalize", "materialize"}:
        original, output, source = map(Path, arguments)
        validate_source(source)
        old, new = (source, POINTER) if action == "normalize" else (POINTER, source)
        output.write_text(rewrite(original.read_text(), old, new))
    else:
        raise ValueError("unknown Staging ingress operation")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError) as exc:
        raise SystemExit(f"Staging ingress: {exc}") from None
