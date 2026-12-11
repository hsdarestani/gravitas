import hashlib
import importlib.util
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
import zipfile

spec = importlib.util.spec_from_file_location("verify_release", Path(__file__).with_name("verify-release.py"))
v = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v)


def tagged(raw):
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def contents(digest):
    return "blobs/sha256/" + digest[7:]


def b(value):
    return json.dumps(value, separators=(",", ":")).encode()


def fixture(root):
    layer = b"fixture image layer"
    config = b({"os": "linux", "architecture": "amd64", "config": {"Labels": {
        "org.opencontainers.image.revision": v.COMMIT,
        "org.opencontainers.image.version": "0.3.0"}}})
    manifest = b({"config": {"digest": tagged(config)}, "layers": [{"digest": tagged(layer)}]})
    data = {contents(tagged(config)): config, contents(tagged(manifest)): manifest,
            contents(tagged(layer)): layer, "index.json": b({"manifests": [{"digest": tagged(manifest)}]}),
            "manifest.json": b([{"Config": contents(tagged(config)), "RepoTags": ["readly-web:" + v.TAG],
                                  "Layers": [contents(tagged(layer))]}])}
    with tarfile.open(root / "readly-web-image.tar", "w") as t:
        for name, raw in data.items():
            info = tarfile.TarInfo(name)
            info.size = len(raw)
            t.addfile(info, io.BytesIO(raw))
    with zipfile.ZipFile(root / "readly-web-source.zip", "w") as z:
        z.comment = v.COMMIT.encode()
        z.writestr("readly/LICENSE", "GPL")
        z.writestr("readly/Dockerfile", "FROM scratch")
    (root / "SHA256SUMS").write_text("".join(
        f"{v.file_hash(root / name)}  {name}\n" for name in sorted(v.FILES) if name.endswith((".tar", ".zip"))))
    (root / "readly-web-release.json").write_bytes(b({"version": "0.3.0", "commit": v.COMMIT,
        "run_id": "123", "tag": v.TAG, "platform": "linux/amd64", "image_digest": tagged(manifest),
        "config_digest": tagged(config)}))


class TestRelease(unittest.TestCase):
    def test_valid_and_corruption(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture(root)
            self.assertEqual(v.verify(root, "123")["commit"], v.COMMIT)
            with self.assertRaises(ValueError):
                v.verify(root, "124")
            with (root / "readly-web-image.tar").open("ab") as stream:
                stream.write(b"unexpected")
            with self.assertRaises(ValueError):
                v.verify(root, "123")

    def test_zip_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with zipfile.ZipFile(root / "bad.zip", "w") as z:
                z.writestr("../escape", b"bad")
            with self.assertRaises(ValueError):
                v.unpack(root / "bad.zip", root / "out")


if __name__ == "__main__":
    unittest.main()
