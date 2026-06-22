import json
import tempfile
import unittest
from pathlib import Path

from permissions import (
    _match_prefix, _match_glob, _match_exact, _classify_and_match,
    PermissionConfigError,
    PermissionDimensions,
    PermissionRule,
    PermissionsConfig,
    load_permissions,
)


class PathMatchTests(unittest.TestCase):
    def test_prefix_matches_path_segments(self):
        self.assertTrue(_match_prefix("chapters/chapter_2.md", "chapters/"))
        self.assertTrue(_match_prefix("chapters/sub/chapter_2.md", "chapters/"))
        self.assertTrue(_match_prefix("planning/finalizations/CH-002/x.json", "planning/finalizations/"))

    def test_prefix_does_not_match_partial_segment(self):
        self.assertFalse(_match_prefix("chapters_extra/x.md", "chapters/"))
        self.assertFalse(_match_prefix("planning_notes/x.md", "planning/"))

    def test_glob_matches_full_path(self):
        self.assertTrue(_match_glob("planning/outlines/volumes/VOL-001.md", "planning/outlines/volumes/*.md"))
        self.assertTrue(_match_glob("ledgers/desire/active/DES-001.md", "ledgers/desire/*/*.md"))
        self.assertTrue(_match_glob("planning/finalizations/CH-002/graph_actions.json", "planning/finalizations/*/graph_actions.json"))

    def test_glob_does_not_match_other_dirs(self):
        self.assertFalse(_match_glob("planning/outlines/global.md", "planning/outlines/volumes/*.md"))

    def test_exact_matches_only_identical(self):
        self.assertTrue(_match_exact("planning/outlines/global.md", "planning/outlines/global.md"))
        self.assertFalse(_match_exact("planning/outlines/global.md.bak", "planning/outlines/global.md"))
        self.assertFalse(_match_exact("planning/outlines/volumes/VOL-001.md", "planning/outlines/global.md"))

    def test_classify_dispatches_by_pattern_shape(self):
        self.assertTrue(_classify_and_match("chapters/x.md", "chapters/"))
        self.assertTrue(_classify_and_match("planning/outlines/volumes/VOL-001.md", "planning/outlines/volumes/*.md"))
        self.assertTrue(_classify_and_match("planning/outlines/global.md", "planning/outlines/global.md"))
        self.assertFalse(_classify_and_match("chapters_extra/x.md", "chapters/"))


_SAMPLE_CONFIG = {
    "global": {
        "read_allow": [
            {"pattern": "planning/outlines/global.md"},
            {"pattern": "planning/outlines/volumes/*.md"},
        ],
        "read_deny": [
            {"pattern": "planning/outlines/global.md", "reason": "大纲已在系统提示中"},
        ],
        "write_allow": [],
        "write_deny": [],
    },
    "roles": {
        "writer_agent": {
            "write_allow": [
                {"pattern": "chapters/"},
                {"pattern": "planning/finalizations/"},
            ],
        },
    },
}


def _write_config(root: Path, config: dict) -> None:
    cfg_dir = root / "config"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    (cfg_dir / "permissions.json").write_text(
        json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8"
    )


class LoadPermissionsTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)

    def test_loads_global_and_roles(self):
        _write_config(self.root, _SAMPLE_CONFIG)
        cfg = load_permissions(self.root)

        self.assertEqual(
            cfg.global_rules.read_allow,
            (PermissionRule("planning/outlines/global.md", None),
             PermissionRule("planning/outlines/volumes/*.md", None)),
        )
        self.assertEqual(
            cfg.global_rules.read_deny,
            (PermissionRule("planning/outlines/global.md", "大纲已在系统提示中"),),
        )
        self.assertEqual(cfg.global_rules.write_allow, ())
        self.assertEqual(cfg.global_rules.write_deny, ())
        self.assertIn("writer_agent", cfg.roles)
        self.assertEqual(
            cfg.roles["writer_agent"].write_allow,
            (PermissionRule("chapters/", None), PermissionRule("planning/finalizations/", None)),
        )

    def test_missing_dimensions_default_to_empty(self):
        _write_config(self.root, {"global": {"read_allow": []}, "roles": {}})
        cfg = load_permissions(self.root)
        self.assertEqual(cfg.global_rules.read_deny, ())
        self.assertEqual(cfg.global_rules.write_allow, ())
        self.assertEqual(cfg.roles, {})

    def test_missing_file_raises(self):
        with self.assertRaises(PermissionConfigError):
            load_permissions(self.root)

    def test_invalid_json_raises(self):
        cfg_dir = self.root / "config"
        cfg_dir.mkdir(parents=True)
        (cfg_dir / "permissions.json").write_text("{not json", encoding="utf-8")
        with self.assertRaises(PermissionConfigError):
            load_permissions(self.root)

    def test_missing_global_key_raises(self):
        _write_config(self.root, {"roles": {}})
        with self.assertRaises(PermissionConfigError):
            load_permissions(self.root)


if __name__ == "__main__":
    unittest.main()
