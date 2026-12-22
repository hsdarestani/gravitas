"""Verify the exact private Readly artifact without mutating production."""
import hashlib
import json
import pathlib
import re
import shutil
import stat
import sys
import tarfile
import zipfile

COMMIT = "2eb9ab0b37e9aa59718a8af2bd56fe22c8f363d7"
TAG = "readly-web-v0.3.1"
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
FILES = {"readly-web-image.tar", "readly-web-source.zip", "SHA256SUMS", "readly-web-release.json"}
MAX_BYTES = 1024**3


def require(test, why):
    if not test:
        raise ValueError(why)


def digest(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


def file_hash(path):
    with path.open("rb") as stream:
        return digest(stream)


def unpack(archive, destination):
    """Extract exactly the four expected files, never paths supplied by ZIP."""
    require(archive.stat().st_size <= MAX_BYTES, "oversized artifact")
    with zipfile.ZipFile(archive) as z:
        entries = z.infolist()
        require(len(entries) == len(FILES) and {i.filename for i in entries} == FILES,
                "unexpected or duplicate artifact entries")
        require(sum(i.file_size for i in entries) <= MAX_BYTES, "oversized expanded artifact")
        for item in entries:
            kind = stat.S_IFMT(item.external_attr >> 16)
            require(kind in (0, stat.S_IFREG), "non-regular artifact")
        destination.mkdir(mode=0o700)
        for item in entries:
            with z.open(item) as reader, (destination / item.filename).open("xb") as writer:
                shutil.copyfileobj(reader, writer)


def verify(root, run_id):
    version, commit = "0.3.1", COMMIT
    if str(run_id) == "50590644956":
        version, commit = "0.4.0", "05ed8354da4f757ea7b71cfccab01b2e3d8406cd"
    tag = "readly-web-v" + version
    for name in FILES:
        require((root / name).is_file() and not (root / name).is_symlink(), "missing or unsafe file")
    meta = json.loads((root / "readly-web-release.json").read_text())
    require(meta["version"] == version and meta["commit"] == commit
            and meta["tag"] == tag and meta["platform"] == "linux/amd64"
            and meta["run_id"] == str(run_id), "wrong release identity")
    for key in ("image_digest", "config_digest"):
        require(DIGEST.fullmatch(meta[key]), "invalid digest")
    expected = {}
    for line in (root / "SHA256SUMS").read_text().splitlines():
        match = re.fullmatch(r"([a-f0-9]{64})  (readly-web-image.tar|readly-web-source.zip)", line)
        require(match and match[2] not in expected, "invalid checksum manifest")
        expected[match[2]] = match[1]
    require(set(expected) == {"readly-web-image.tar", "readly-web-source.zip"}, "incomplete manifest")
    for name, want in expected.items():
        require(file_hash(root / name) == want, f"checksum mismatch: {name}")
    with zipfile.ZipFile(root / "readly-web-source.zip") as source:
        require(source.comment.decode("ascii") == commit, "source archive commit mismatch")
        require("readly/LICENSE" in source.namelist() and "readly/Dockerfile" in source.namelist(),
                "missing matching GPL source")
        require(source.testzip() is None, "corrupt source")
    with tarfile.open(root / "readly-web-image.tar", mode="r:") as image:
        members = image.getmembers()
        names = {m.name: m for m in members}
        require(len(names) == len(members), "duplicate image tar entries")
        def blob(d):
            require(DIGEST.fullmatch(d), "invalid blob digest")
            member = names.get("blobs/sha256/" + d[7:])
            require(member and member.isfile(), "missing regular blob")
            require(digest(image.extractfile(member)) == d[7:], "blob integrity mismatch")
            return image.extractfile(member)
        index = json.load(image.extractfile("index.json"))
        require(len(index["manifests"]) == 1 and
                index["manifests"][0]["digest"] == meta["image_digest"], "manifest mismatch")
        manifest = json.load(blob(meta["image_digest"]))
        require(manifest["config"]["digest"] == meta["config_digest"], "config reference mismatch")
        config = json.load(blob(meta["config_digest"]))
        require(config["architecture"] == "amd64" and config["os"] == "linux", "platform mismatch")
        labels = config["config"]["Labels"]
        require(labels["org.opencontainers.image.revision"] == commit
                and labels["org.opencontainers.image.version"] == version, "image label mismatch")
        for layer in manifest["layers"]:
            blob(layer["digest"]).close()
        compat = json.load(image.extractfile("manifest.json"))
        require(len(compat) == 1 and compat[0]["Config"] == "blobs/sha256/" + meta["config_digest"][7:],
                "Docker compatibility manifest config mismatch")
        require(compat[0]["RepoTags"] == ["readly-web:" + tag], "unexpected image tag")
        require(compat[0]["Layers"] == ["blobs/sha256/" + l["digest"][7:] for l in manifest["layers"]],
                "Docker compatibility manifest layer mismatch")
    return meta


if __name__ == "__main__":
    mode, path, run_id = sys.argv[1:4]
    require(re.fullmatch(r"[1-9][0-9]{0,19}", run_id), "invalid run")
    if mode == "unpack":
        root = pathlib.Path(sys.argv[4])
        unpack(pathlib.Path(path), root)
    elif mode == "verify":
        root = pathlib.Path(path)
    else:
        raise ValueError("invalid operation")
    print(json.dumps(verify(root, run_id), sort_keys=True))
