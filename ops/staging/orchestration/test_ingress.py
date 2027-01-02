import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("orchestration_ingress", Path(__file__).with_name("ingress.py"))
ingress = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ingress)

ONE = Path("/opt/gravitas-workspace-staging/releases/" + "1" * 40 + "/source")
TWO = Path("/opt/gravitas-workspace-staging/releases/" + "2" * 40 + "/source")


def vhost(root):
    return (
        "server {\n    server_name staging.graviquest.com;\n"
        f"    root {root};\n"
        f"    location = /about {{ alias {root}/assets/staging-previews/about.html; }}\n"
        "    location /api/ { proxy_pass http://127.0.0.1:18000; }\n"
        "    location /nextcloud/ { proxy_pass http://127.0.0.1:18081/; }\n}\n"
    )


class IsolatedIngress(unittest.TestCase):
    def test_code_only_switch_and_rollback_keep_identical_ingress(self):
        stable = ingress.rewrite(vhost(ONE), ONE, ingress.POINTER)
        self.assertEqual(stable, ingress.rewrite(vhost(TWO), TWO, ingress.POINTER))
        self.assertEqual(vhost(ONE), ingress.rewrite(stable, ingress.POINTER, ONE))
        self.assertIn("proxy_pass http://127.0.0.1:18081/", stable)

    def test_new_route_would_require_protected_ingress_update(self):
        stable = ingress.rewrite(vhost(ONE), ONE, ingress.POINTER)
        changed = vhost(TWO).replace("location = /about", "location = /support")
        self.assertNotEqual(stable, ingress.rewrite(changed, TWO, ingress.POINTER))

    def test_reject_production_and_mixed_server_names(self):
        for names in ["graviquest.com", "staging.graviquest.com graviquest.com"]:
            with self.subTest(names=names), self.assertRaisesRegex(ValueError, "Staging-only"):
                ingress.rewrite(vhost(ONE).replace(ingress.DOMAIN, names), ONE, ingress.POINTER)

    def test_reject_another_pinned_root_or_unmanaged_path_reference(self):
        pinned_alias = vhost(ONE).replace(f"alias {ONE}", f"alias {TWO}")
        outside_directive = vhost(ONE).replace("location /api/", f"# {ONE}\n    location /api/")
        for config in [pinned_alias, outside_directive]:
            with self.subTest(config=config), self.assertRaises(ValueError):
                ingress.rewrite(config, ONE, ingress.POINTER)

    def test_atomic_pointer_switch_and_recovery(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            old, new, pointer = base / "old", base / "new", base / "public-current"
            old.mkdir()
            new.mkdir()
            with patch.object(ingress, "BASE", base), patch.object(ingress, "POINTER", pointer), \
                 patch.object(ingress, "ROOT_UID", os.getuid()), patch.object(ingress, "validate_source"), \
                 patch.object(ingress, "validate_parent"):
                with patch.object(ingress.os, "replace", wraps=ingress.os.replace) as replace:
                    for source in [old, new, old]:
                        ingress.point(source)
                        self.assertEqual(pointer.resolve(), source)
                    self.assertEqual(replace.call_count, 3)

    def test_never_replace_regular_file_at_pointer(self):
        with tempfile.TemporaryDirectory() as folder:
            pointer = Path(folder) / "public-current"
            pointer.write_text("keep")
            with patch.object(ingress, "POINTER", pointer), patch.object(ingress, "validate_source"), \
                 patch.object(ingress, "validate_parent"), self.assertRaisesRegex(ValueError, "unmanaged"):
                ingress.point(ONE)
            self.assertEqual(pointer.read_text(), "keep")


if __name__ == "__main__":
    unittest.main()
