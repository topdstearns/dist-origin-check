import bz2
import io
import json
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

from dist_origin_check.audit import AuditError, MAX_RECORD, audit, zstd


DIST = "demo_project-1.0.dist-info"
LOCAL = b'{"url":"file:///SYNTHETIC/BUILD/PRIVATE_MARKER","dir_info":{}}'
REMOTE = b'{"url":"https://example.invalid/releases/demo.whl","archive_info":{}}'


def tar_bytes(members):
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as archive:
        for name, data in members:
            item = tarfile.TarInfo(name)
            item.size = len(data)
            archive.addfile(item, io.BytesIO(data))
    return out.getvalue()


def wheel(path, members=()):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(DIST + "/WHEEL", "Wheel-Version: 1.0\n")
        archive.writestr(DIST + "/METADATA", "Metadata-Version: 2.4\nName: demo-project\nVersion: 1.0\n")
        for name, data in members:
            archive.writestr(name, data)
    return path


def conda_v2(path, members):
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("metadata.json", '{"conda_pkg_format_version":2}')
        archive.writestr("info-demo.tar.zst", zstd.compress(tar_bytes([("info/recipe/" + DIST + "/direct_url.json", LOCAL)])))
        archive.writestr("pkg-demo.tar.zst", zstd.compress(tar_bytes(members)))
    return path


class OriginAuditTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_wheel_local_and_remote_origins(self):
        data_record = "demo_project-1.0.data/purelib/helper-2.dist-info/direct_url.json"
        path = wheel(self.root / "demo.whl", [(DIST + "/direct_url.json", LOCAL), (data_record, REMOTE)])
        report = audit(path)
        self.assertEqual(report["result"], "local-file-origin")
        self.assertCountEqual(report["origins"], [{"distribution": "demo-project", "origin": "file"},
                                                  {"distribution": "helper", "origin": "other-url"}])
        self.assertNotIn("PRIVATE_MARKER", json.dumps(report))
        self.assertNotIn("example.invalid", json.dumps(report))

    def test_records_in_examples_do_not_affect_the_result(self):
        path = wheel(self.root / "demo.whl", [("examples/" + DIST + "/direct_url.json", LOCAL)])
        self.assertEqual(audit(path)["origins"], [])
        path = conda_v2(self.root / "demo.conda", [("share/tests/" + DIST + "/direct_url.json", LOCAL)])
        self.assertEqual(audit(path), {"format": "conda-v2", "result": "no-local-file-origin", "origins": []})

    def test_conda_layouts_and_repeated_installations(self):
        roots = ["./site-packages/", "Lib/site-packages/", "lib/python3.13t/site-packages/"]
        members = [(root + DIST + "/direct_url.json", LOCAL) for root in roots]
        for ext in ("conda", "tar.bz2"):
            with self.subTest(ext=ext):
                path = self.root / ("demo." + ext)
                if ext == "conda":
                    conda_v2(path, members)
                else:
                    index = ("info/index.json", b'{"name":"demo-project","version":"1.0"}')
                    path.write_bytes(bz2.compress(tar_bytes([index, *members])))
                report = audit(path)
                self.assertEqual(report["result"], "local-file-origin")
                self.assertEqual(len(report["origins"]), 3)

    def test_metadata_errors_cannot_pass(self):
        path = self.root / "bad.whl"
        for data in (b"{x", b"[]", b"{}", b'{"url":42}', b'{"url":"relative/path"}',
                     b'{"url":"C:\\\\build\\\\dir"}', b" " * (MAX_RECORD + 1)):
            with self.subTest(size=len(data)):
                wheel(path, [(DIST + "/direct_url.json", data)])
                with self.assertRaises(AuditError):
                    audit(path)
        members = [("site-packages/" + DIST + "/direct_url.json", LOCAL)] * 2
        with self.assertRaisesRegex(AuditError, "duplicate-origin"):
            audit(conda_v2(self.root / "duplicate.conda", members))

    def test_unsupported_or_incomplete_containers(self):
        with self.assertRaisesRegex(AuditError, "unsupported-format"):
            audit(self.root / "demo.zip")
        for suffix in ("whl", "conda", "tar.bz2"):
            with self.subTest(suffix=suffix):
                path = self.root / ("demo." + suffix)
                path.write_bytes(b"not an archive")
                with self.assertRaises(AuditError):
                    audit(path)
        legacy = self.root / "empty.tar.bz2"
        legacy.write_bytes(bz2.compress(tar_bytes([])))
        with self.assertRaisesRegex(AuditError, "invalid-conda-package"):
            audit(legacy)
        with zipfile.ZipFile(self.root / "empty.whl", "w"):
            pass
        with self.assertRaisesRegex(AuditError, "invalid-wheel"):
            audit(self.root / "empty.whl")

    def test_cli_returns_all_results_without_printing_paths(self):
        bad = wheel(self.root / "PRIVATE_ARTIFACT.whl", [(DIST + "/direct_url.json", LOCAL)])
        ok = wheel(self.root / "ok.whl", [(DIST + "/direct_url.json", REMOTE)])
        for inputs, expected in (([ok], 0), ([ok, bad], 1), ([bad, self.root / "PRIVATE_INPUT.whl", ok], 2)):
            proc = subprocess.run([sys.executable, "-I", "-m", "dist_origin_check", *map(str, inputs)],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, expected, proc.stderr)
            self.assertNotIn("PRIVATE", proc.stdout + proc.stderr)
            self.assertNotIn(str(self.root), proc.stdout + proc.stderr)
            self.assertEqual([a["input"] for a in json.loads(proc.stdout)["artifacts"]],
                             list(range(1, len(inputs) + 1)))


if __name__ == "__main__":
    unittest.main()
