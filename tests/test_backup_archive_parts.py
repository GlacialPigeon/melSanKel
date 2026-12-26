"""The full archive is written in parts into one encrypted stream, and read back part by part (4.11)."""
from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "src"), str(Path(__file__).parent)]
import backup_archive as archive
import backup_inventory as inventory

HAVE_AGE = bool(shutil.which("age") and shutil.which("age-keygen"))
HOST = {field: "x" for field in archive.HOST_FIELDS}


def keys():
    text = subprocess.run(["age-keygen"], capture_output=True, text=True, check=True)
    secret = next(line for line in text.stdout.splitlines() if line.startswith("AGE-SECRET-KEY-1"))
    public = subprocess.run(["age-keygen", "-y"], input=secret, capture_output=True, text=True, check=True).stdout.strip()
    return secret, public


@unittest.skipUnless(HAVE_AGE, "age is required")
class Parts(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="melsankel-parts-")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.secret, self.public = keys()
        for slug in ("core", "blog", "wiki"):
            (self.base / slug / "data").mkdir(parents=True)
            (self.base / slug / "data" / "file").write_text(slug + " data")
            (self.base / slug / "compose.yaml").write_text("services: {}\n")
        self.roots = [{"source": str(self.base / slug), "archive": slug, "kind": "bind", "mount": {}} for slug in ("core", "blog", "wiki")]

    def files_of(self, slug):
        selected, files = [], {}
        folder = self.base / slug
        for path in [folder, *sorted(folder.rglob("*"))]:
            name = slug if path == folder else slug + "/" + path.relative_to(folder).as_posix()
            selected.append((name, path))
            files[name] = inventory.metadata(path)
        return files, selected

    def header(self, names=("core", "blog", "wiki")):
        roots = [root for root in self.roots if root["archive"] in names]
        return {"version": archive.VERSION, "profile": "full", "created": "20261222T000000Z", "host": HOST,
                "inventory": {"roots": roots, "images": {}, "apps": list(names), "stacks_dir": str(self.base)},
                "parts": [{"name": ("core" if name == "core" else "app:" + name), "roots": [name]} for name in names]}

    def write_all(self, name="a.age", names=("core", "blog", "wiki"), groups=()):
        destination = self.base / name
        writer = archive.Writer(destination, self.public, self.header(names))
        for slug in names:
            files, selected = self.files_of(slug)
            writer.add_part("core" if slug == "core" else "app:" + slug, files, selected)
        return destination, writer.finish(groups)

    def test_three_parts_come_back_as_one_manifest(self):
        destination, written = self.write_all(groups=[{"name": "core", "stopped_s": 5}])
        out = self.base / "out"
        manifest = archive.extract(destination, out, self.secret)
        self.assertEqual(set(manifest["files"]), set(written["files"]))
        self.assertEqual((out / "wiki/data/file").read_text(), "wiki data")
        self.assertEqual(manifest["groups"], [{"name": "core", "stopped_s": 5}])
        self.assertEqual([part["name"] for part in manifest["parts"]], ["core", "app:blog", "app:wiki"])

    def test_the_old_one_part_write_still_works(self):
        files, selected = self.files_of("core")
        header = self.header(("core",))
        manifest = {**{key: value for key, value in header.items() if key != "parts"}, "files": files}
        archive.write(self.base / "one.age", self.public, manifest, selected)
        self.assertEqual(set(archive.extract(self.base / "one.age", self.base / "o", self.secret)["files"]), set(files))

    def test_a_writer_that_stops_leaves_no_file(self):
        destination = self.base / "gone.age"
        writer = archive.Writer(destination, self.public, self.header())
        files, selected = self.files_of("core")
        writer.add_part("core", files, selected)
        writer.abort()
        self.assertFalse(destination.exists())
        with self.assertRaises(RuntimeError):
            writer.add_part("app:blog", *self.files_of("blog"))

    def test_finishing_before_every_part_is_refused(self):
        destination = self.base / "short.age"
        writer = archive.Writer(destination, self.public, self.header())
        writer.add_part("core", *self.files_of("core"))
        with self.assertRaisesRegex(RuntimeError, "not complete"):
            writer.finish()
        self.assertFalse(destination.exists())

    def test_parts_must_follow_the_plan(self):
        writer = archive.Writer(self.base / "order.age", self.public, self.header())
        with self.assertRaisesRegex(RuntimeError, "planned order"):
            writer.add_part("app:blog", *self.files_of("blog"))
        self.assertFalse((self.base / "order.age").exists())

    def test_a_file_outside_its_part_is_refused(self):
        writer = archive.Writer(self.base / "outside.age", self.public, self.header())
        files, selected = self.files_of("blog")
        with self.assertRaisesRegex(RuntimeError, "outside its part"):
            writer.add_part("core", files, selected)

    def test_a_file_that_changes_while_it_is_copied_is_refused(self):
        writer = archive.Writer(self.base / "change.age", self.public, self.header(("core",)))
        files, selected = self.files_of("core")
        (self.base / "core/data/file").write_text("changed afterwards")
        with self.assertRaisesRegex(RuntimeError, "changed during backup"):
            writer.add_part("core", files, selected)
        self.assertFalse((self.base / "change.age").exists())

    # --- reading: what a damaged or hostile archive can do -------------------------------------------------

    def forge(self, members, name="forged.age"):
        raw = io.BytesIO()
        with tarfile.open(fileobj=raw, mode="w|gz") as tar:
            for member_name, content in members:
                info = tarfile.TarInfo(member_name)
                data = content if isinstance(content, bytes) else json.dumps(content).encode()
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        destination = self.base / name
        subprocess.run(["age", "-r", self.public, "-o", str(destination)], input=raw.getvalue(), check=True)
        return destination

    def good_members(self, with_end=True, extra=()):
        header = self.header(("core",))
        files, _ = self.files_of("core")
        members = [(archive.MANIFEST, header), (archive.PART.format(0), {"name": "core", "files": files})]
        for name, meta in files.items():
            if meta["type"] == "file":
                members.append((name, (self.base / name).read_bytes()))
            else:
                members.append((name, b""))
        members.extend(extra)
        if with_end:
            members.append((archive.END, {"parts": ["core"], "groups": []}))
        return members

    def test_a_forged_but_well_formed_archive_is_not_the_test_oracle(self):
        # directories carry no data in a real archive; this shows only that a missing end marker is what is refused
        with self.assertRaisesRegex(RuntimeError, "Incomplete|mismatch|Invalid"):
            archive.extract(self.forge(self.good_members(with_end=False)), self.base / "x1", self.secret)
        self.assertFalse((self.base / "x1").exists())

    def test_nothing_may_follow_the_end_marker(self):
        members = self.good_members()
        members.append(("core/data/late", b"late"))
        with self.assertRaises(RuntimeError):
            archive.extract(self.forge(members), self.base / "x2", self.secret)
        self.assertFalse((self.base / "x2").exists())

    def test_a_file_before_any_list_is_refused(self):
        members = [(archive.MANIFEST, self.header(("core",))), ("core/data/file", b"x")]
        with self.assertRaisesRegex(RuntimeError, "Unlisted"):
            archive.extract(self.forge(members), self.base / "x3", self.secret)

    def test_a_missing_header_is_refused(self):
        with self.assertRaises(RuntimeError):
            archive.extract(self.forge([("core/data/file", b"x")]), self.base / "x4", self.secret)

    def test_a_part_list_for_a_file_outside_its_roots_is_refused(self):
        header = self.header(("core",))
        files, _ = self.files_of("blog")
        members = [(archive.MANIFEST, header), (archive.PART.format(0), {"name": "core", "files": files})]
        with self.assertRaises(RuntimeError):
            archive.extract(self.forge(members), self.base / "x5", self.secret)

    def test_an_old_archive_says_so(self):
        header = {**self.header(("core",)), "version": 3}
        with self.assertRaisesRegex(RuntimeError, "older version"):
            archive.extract(self.forge([(archive.MANIFEST, header)]), self.base / "x6", self.secret)

    def test_the_parts_of_the_header_must_cover_every_root(self):
        header = self.header()
        header["parts"] = header["parts"][:2]
        with self.assertRaises(RuntimeError):
            archive.Writer(self.base / "cover.age", self.public, header)

    def test_a_root_in_two_parts_is_refused(self):
        header = self.header()
        header["parts"][1]["roots"] = ["core", "blog"]
        with self.assertRaises(RuntimeError):
            archive.Writer(self.base / "twice.age", self.public, header)


if __name__ == "__main__":
    unittest.main()
