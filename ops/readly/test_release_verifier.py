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


def fixture(root, version="0.3.1", commit=v.COMMIT, run_id="123"):
    tag = "readly-web-v" + version
    layer = b"fixture image layer"
    config = b({"os": "linux", "architecture": "amd64", "config": {"Labels": {
        "org.opencontainers.image.revision": commit,
        "org.opencontainers.image.version": version}}})
    manifest = b({"config": {"digest": tagged(config)}, "layers": [{"digest": tagged(layer)}]})
    data = {contents(tagged(config)): config, contents(tagged(manifest)): manifest,
            contents(tagged(layer)): layer, "index.json": b({"manifests": [{"digest": tagged(manifest)}]}),
            "manifest.json": b([{"Config": contents(tagged(config)), "RepoTags": ["readly-web:" + tag],
                                  "Layers": [contents(tagged(layer))]}])}
    with tarfile.open(root / "readly-web-image.tar", "w") as t:
        for name, raw in data.items():
            info = tarfile.TarInfo(name)
            info.size = len(raw)
            t.addfile(info, io.BytesIO(raw))
    with zipfile.ZipFile(root / "readly-web-source.zip", "w") as z:
        z.comment = commit.encode()
        z.writestr("readly/LICENSE", "GPL")
        z.writestr("readly/Dockerfile", "FROM scratch")
    (root / "SHA256SUMS").write_text("".join(
        f"{v.file_hash(root / name)}  {name}\n" for name in sorted(v.FILES) if name.endswith((".tar", ".zip"))))
    (root / "readly-web-release.json").write_bytes(b({"version": version, "commit": commit,
        "run_id": run_id, "tag": tag, "platform": "linux/amd64", "image_digest": tagged(manifest),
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

    def test_oidc_release_pin(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fixture(root, "0.4.0", "05ed8354da4f757ea7b71cfccab01b2e3d8406cd", "50590644956")
            self.assertEqual(v.verify(root, "50590644956")["version"], "0.4.0")
            with self.assertRaises(ValueError):
                v.verify(root, "48976937515")
            fixture(root, "0.4.0", v.COMMIT, "50590644956")
            with self.assertRaises(ValueError):
                v.verify(root, "50590644956")

    def test_zip_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with zipfile.ZipFile(root / "bad.zip", "w") as z:
                z.writestr("../escape", b"bad")
            with self.assertRaises(ValueError):
                v.unpack(root / "bad.zip", root / "out")


if __name__ == "__main__":
    unittest.main()
