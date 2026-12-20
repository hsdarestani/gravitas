"""Read-only inventory of selected Nextcloud objects from the offline backups."""

import tarfile
from hashlib import file_digest, sha256
from pathlib import PurePosixPath

from .projection import require

SOURCE_ARCHIVE = "856833b650817532c803e825c4becefd295d85e5195a8d9e49b726e3dad2f5ba"


def clean(path):
    candidate = PurePosixPath(path)
    require(
        not candidate.is_absolute()
        and ".." not in candidate.parts
        and candidate.parts
        and "\\" not in path,
        "unsafe native path",
    )
    return candidate


def selected(index, source, nextcloud):
    """Both cursors must refer to immutable offline restores, never live services."""
    pending = {}
    tombstones = []
    for item in index:
        source.execute(
            "SELECT project_id,path,file_id,etag,deleted,base_content FROM core_canonicalfile WHERE id=%s",
            (item["id"],),
        )
        row = source.fetchone()
        require(
            row
            and row[:5]
            == tuple(
                item[k] for k in ("project_id", "path", "file_id", "etag", "deleted")
            ),
            "staging snapshot does not match the reviewed manifest",
        )
        if item["deleted"]:
            tombstones.append(item["id"])
            continue
        path = clean(item["path"])
        # OC-FileId contains a zero-padded numeric fileid and an instance suffix.
        # Resolve against the verified database by exact suffix path AND entity tag.
        nextcloud.execute(
            """SELECT fileid,path,size FROM oc_filecache
                             WHERE etag=%s AND right(path,length(%s))=%s""",
            (item["etag"].strip('"'), "/" + str(path), "/" + str(path)),
        )
        matches = []
        for native_id, key, size in nextcloud.fetchall():
            if not (
                item["file_id"] == str(native_id)
                or item["file_id"].startswith(f"{native_id:08d}")
            ):
                continue
            key = clean(key)
            if "__groupfolders" in key.parts:
                n = key.parts.index("__groupfolders")
                if key.parts[n + 1].isdecimal() and key.parts[n + 2 :] == path.parts:
                    matches.append((PurePosixPath(*key.parts[n:]), size))
        require(len(matches) == 1, "no unique verified Team Folder object")
        key, size = matches[0]
        require(key not in pending and size >= 0, "ambiguous native storage key")
        pending[key] = (item, size, sha256(row[5].encode()).hexdigest())
    return pending, tombstones


def inspect_archive(stream, pending):
    require(
        file_digest(stream, "sha256").hexdigest() == SOURCE_ARCHIVE,
        "unexpected Nextcloud archive",
    )
    stream.seek(0)
    found = {}
    with tarfile.open(fileobj=stream, mode="r|*") as tar:
        for entry in tar:
            if "__groupfolders/" not in entry.name:
                continue
            parts = clean(entry.name).parts
            if "__groupfolders" not in parts:
                continue
            key = PurePosixPath(*parts[parts.index("__groupfolders") :])
            if key not in pending:
                continue
            item, size, expected = pending[key]
            require(
                key not in found and entry.isfile() and entry.size == size,
                "invalid archive member",
            )
            with tar.extractfile(entry) as handle:
                digest = file_digest(handle, "sha256").hexdigest()
            require(
                digest == expected,
                "native file differs from last synchronized revision",
            )
            found[key] = {
                "source": item["id"],
                "target_project": item["target_project_id"],
                "sha256": digest,
            }
    require(found.keys() == pending.keys(), "missing native object")
    return sorted(found.values(), key=lambda row: row["source"])
