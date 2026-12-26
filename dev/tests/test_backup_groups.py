"""Core first, then one group per user application; shared data keeps applications together (D21, 4.11)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "src")]
import backup_groups as groups


def root(archive, kind="bind", **extra):
    return {"source": "/s/" + archive, "archive": archive, "kind": kind, "mount": {}, **extra}


def inventory(*slugs, extra=()):
    roots = [root(slug, app=slug) for slug in slugs]
    roots += [root("_lab/apps.json", "control"), root("melsankel/config.toml", "config")]
    roots += list(extra)
    return {"apps": list(slugs), "roots": roots}


class Plan(unittest.TestCase):
    def names(self, result):
        return [group["name"] for group in result]

    def test_core_only(self):
        result = groups.plan_groups(inventory("pihole", "ntfy"), set())
        self.assertEqual(self.names(result), ["core"])
        self.assertEqual(result[0]["slugs"], ["pihole", "ntfy"])
        self.assertEqual(set(result[0]["roots"]), {"pihole", "ntfy", "_lab/apps.json", "melsankel/config.toml"})
        self.assertTrue(result[0]["core"])

    def test_every_user_app_is_its_own_group_in_alphabetical_order(self):
        result = groups.plan_groups(inventory("pihole", "wiki", "blog"), {"wiki", "blog"})
        self.assertEqual(self.names(result), ["core", "app:blog", "app:wiki"])
        self.assertEqual(result[1]["roots"], ["blog"])
        self.assertEqual(result[0]["slugs"], ["pihole"])
        self.assertFalse(result[1]["core"])

    def test_control_files_and_config_stay_with_the_core(self):
        result = groups.plan_groups(inventory("pihole", "blog"), {"blog"})
        self.assertIn("_lab/apps.json", result[0]["roots"])
        self.assertNotIn("_lab/apps.json", result[1]["roots"])

    def test_a_folder_that_only_one_app_mounts_goes_with_that_app(self):
        shared = root("_external/aaa", bindings=[{"app": "blog", "service": "web", "target": "/data"}])
        result = groups.plan_groups(inventory("pihole", "blog", "wiki", extra=[shared]), {"blog", "wiki"})
        self.assertIn("_external/aaa", result[1]["roots"])
        self.assertEqual(result[1]["name"], "app:blog")

    def test_apps_that_share_a_folder_are_stopped_together(self):
        shared = root("_external/media", bindings=[{"app": "wiki", "service": "a", "target": "/m"}, {"app": "blog", "service": "b", "target": "/m"}])
        result = groups.plan_groups(inventory("pihole", "blog", "wiki", "zed", extra=[shared]), {"blog", "wiki", "zed"})
        self.assertEqual(self.names(result), ["core", "app:blog+wiki", "app:zed"])
        self.assertEqual(sorted(result[1]["slugs"]), ["blog", "wiki"])
        self.assertIn("_external/media", result[1]["roots"])
        self.assertEqual(set(result[1]["roots"]), {"blog", "wiki", "_external/media"})

    def test_an_app_that_shares_data_with_the_core_joins_the_core(self):
        shared = root("_external/dns", bindings=[{"app": "pihole", "service": "a", "target": "/x"}, {"app": "blog", "service": "b", "target": "/x"}])
        result = groups.plan_groups(inventory("pihole", "blog", "wiki", extra=[shared]), {"blog", "wiki"})
        self.assertEqual(self.names(result), ["core", "app:wiki"])
        self.assertEqual(sorted(result[0]["slugs"]), ["blog", "pihole"])
        self.assertIn("blog", result[0]["roots"])

    def test_a_file_that_an_app_refers_to_is_its_own(self):
        env = root("_external/env", users=["blog"])
        result = groups.plan_groups(inventory("pihole", "blog", extra=[env]), {"blog"})
        self.assertIn("_external/env", result[1]["roots"])

    def test_a_root_nobody_claims_is_the_cores(self):
        loose = root("_external/loose")
        result = groups.plan_groups(inventory("pihole", "blog", extra=[loose]), {"blog"})
        self.assertIn("_external/loose", result[0]["roots"])

    def test_an_app_using_another_apps_folder_makes_them_one_group(self):
        borrowed = dict(root("wiki", app="wiki"), users=["blog"])
        inv = inventory("pihole", "blog")
        inv["apps"].append("wiki")
        inv["roots"].append(borrowed)
        result = groups.plan_groups(inv, {"blog", "wiki"})
        self.assertEqual(self.names(result), ["core", "app:blog+wiki"])

    def test_every_root_is_in_exactly_one_group(self):
        shared = root("_external/media", bindings=[{"app": "wiki"}, {"app": "blog"}])
        inv = inventory("pihole", "blog", "wiki", "zed", extra=[shared, root("_external/x", users=["zed"])])
        result = groups.plan_groups(inv, {"blog", "wiki", "zed"})
        every = [name for group in result for name in group["roots"]]
        self.assertEqual(sorted(every), sorted(item["archive"] for item in inv["roots"]))
        self.assertEqual(len(every), len(set(every)))

    def test_parts_for_the_archive_header(self):
        result = groups.plan_groups(inventory("pihole", "blog"), {"blog"})
        self.assertEqual(groups.parts(result), [{"name": "core", "roots": result[0]["roots"]}, {"name": "app:blog", "roots": ["blog"]}])


if __name__ == "__main__":
    unittest.main()
