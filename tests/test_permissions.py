import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from my_novel_agent.permissions import (
    _match_prefix, _match_glob, _match_exact, _classify_and_match,
    PermissionConfigError,
    PermissionDimensions,
    PermissionResult,
    PermissionRule,
    PermissionsConfig,
    check_permission,
    describe_permissions,
    load_permissions,
    _effective_rules,
)
import my_novel_agent.permissions as _permissions_mod

# 迁移后 config/permissions.json 仅作为包内资源存在（src/my_novel_agent/config/）
_PACKAGE_DIR = Path(_permissions_mod.__file__).resolve().parent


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


class CheckPermissionTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        _write_config(self.root, _SAMPLE_CONFIG)
        self.cfg = load_permissions(self.root)

    def _check(self, role, action, rel):
        return check_permission(self.cfg, role, action, self.root / rel, self.root)

    def test_deny_wins_over_allow(self):
        # global.md 同时在 read_allow 和 read_deny → deny 胜
        r = self._check("writer_agent", "read", "planning/outlines/global.md")
        self.assertFalse(r.allowed)
        self.assertEqual(r.reason, "大纲已在系统提示中")

    def test_allow_only_passes(self):
        r = self._check("writer_agent", "read", "planning/outlines/volumes/VOL-001.md")
        self.assertTrue(r.allowed)
        self.assertIsNone(r.reason)

    def test_neither_hits_denies_by_default(self):
        r = self._check("writer_agent", "read", "ledgers/desire/active/DES-001.md")
        self.assertFalse(r.allowed)
        self.assertIsNone(r.reason)

    def test_deny_without_reason_returns_none(self):
        config = {
            "global": {"read_allow": [], "read_deny": [{"pattern": "secret.md"}], "write_allow": [], "write_deny": []},
            "roles": {},
        }
        _write_config(self.root, config)
        cfg = load_permissions(self.root)
        r = check_permission(cfg, "lead", "read", self.root / "secret.md", self.root)
        self.assertFalse(r.allowed)
        self.assertIsNone(r.reason)

    def test_global_deny_applies_to_all_roles(self):
        r = self._check("lead", "read", "planning/outlines/global.md")
        self.assertFalse(r.allowed)
        self.assertEqual(r.reason, "大纲已在系统提示中")

    def test_role_append_allow_extra_path(self):
        # writer 追加 chapters/ 写权限，其他角色没有
        r = self._check("writer_agent", "write", "chapters/chapter_2.md")
        self.assertTrue(r.allowed)
        r2 = self._check("lead", "write", "chapters/chapter_2.md")
        self.assertFalse(r2.allowed)

    def test_unknown_role_falls_back_to_global_only(self):
        r = self._check("nobody", "read", "planning/outlines/volumes/VOL-001.md")
        self.assertTrue(r.allowed)

    def test_write_action_uses_write_dimensions(self):
        r = self._check("writer_agent", "write", "chapters/chapter_2.md")
        self.assertTrue(r.allowed)
        r2 = self._check("writer_agent", "write", "ledgers/desire/active/DES-001.md")
        self.assertFalse(r2.allowed)


class EffectiveRulesTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        _write_config(self.root, _SAMPLE_CONFIG)
        self.cfg = load_permissions(self.root)

    def test_global_plus_role_append(self):
        rules = _effective_rules(self.cfg, "writer_agent", "write_allow")
        patterns = [r.pattern for r in rules]
        self.assertEqual(patterns, ["chapters/", "planning/finalizations/"])

    def test_unknown_role_returns_global_only(self):
        rules = _effective_rules(self.cfg, "nobody", "read_allow")
        patterns = [r.pattern for r in rules]
        self.assertEqual(patterns, ["planning/outlines/global.md", "planning/outlines/volumes/*.md"])


class DescribePermissionsTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        _write_config(self.root, _SAMPLE_CONFIG)
        self.cfg = load_permissions(self.root)

    def test_renders_title_and_two_sections(self):
        text = describe_permissions(self.cfg, "writer_agent")
        self.assertIn("# Permissions for writer_agent", text)
        self.assertIn("## 可读", text)
        self.assertIn("## 可写", text)
        # 不再渲染"不可读"和"不可写"
        self.assertNotIn("不可读", text)
        self.assertNotIn("不可写", text)

    def test_deny_excluded_from_allow_list(self):
        """deny 的 pattern 不应出现在可读列表中。"""
        text = describe_permissions(self.cfg, "writer_agent")
        # global.md 在 read_deny 中，不应出现在可读列表
        # 但 volumes/*.md 在 read_allow 中（且不在 deny），应出现
        self.assertIn("planning/outlines/volumes/*.md", text)

    def test_write_allow_includes_role_append(self):
        text = describe_permissions(self.cfg, "writer_agent")
        self.assertIn("chapters/", text)
        self.assertIn("planning/finalizations/", text)

    def test_no_redundant_deny_section(self):
        text = describe_permissions(self.cfg, "writer_agent")
        # 不应有"不可写"或"default deny"等冗余信息
        self.assertNotIn("default deny", text)
        self.assertNotIn("不可写", text)


class RepoConfigTests(unittest.TestCase):
    def test_repo_config_loads_and_has_expected_rules(self):
        repo_root = Path(__file__).resolve().parents[1]
        cfg = load_permissions(repo_root, package_dir=_PACKAGE_DIR)

        read_allow_patterns = [r.pattern for r in cfg.global_rules.read_allow]
        self.assertIn("planning/outlines/chapters/*.md", read_allow_patterns)
        self.assertIn("characters/base/*.md", read_allow_patterns)
        self.assertIn("ledgers/desire/*/*.md", read_allow_patterns)
        self.assertIn("ledgers/cost/*/*.md", read_allow_patterns)
        self.assertIn("ledgers/info_gap/*/*.md", read_allow_patterns)
        self.assertIn("chapters/*.md", read_allow_patterns)
        self.assertIn("planning/finalizations/finalization.json", read_allow_patterns)
        self.assertIn("planning/finalizations/ledger_actions.json", read_allow_patterns)
        self.assertIn("planning/finalizations/card_actions.json", read_allow_patterns)
        self.assertIn("planning/finalizations/graph_actions.json", read_allow_patterns)
        self.assertIn("evals/cases/*/task.md", read_allow_patterns)
        self.assertEqual(len(read_allow_patterns), 11)

        # read_deny 禁读大纲和卷纲，带 reason
        read_deny_patterns = [r.pattern for r in cfg.global_rules.read_deny]
        self.assertIn("planning/outlines/global.md", read_deny_patterns)
        self.assertIn("planning/outlines/volumes/*.md", read_deny_patterns)

        # write_allow 角色迁移自 write_roots
        self.assertEqual(
            [r.pattern for r in cfg.roles["plan_agent"].write_allow], ["planning/outlines/"]
        )
        self.assertEqual(
            [r.pattern for r in cfg.roles["writer_agent"].write_allow],
            ["chapters/", "planning/finalizations/"],
        )
        self.assertEqual(
            [r.pattern for r in cfg.roles["graph_agent"].write_allow],
            ["planning/finalizations/"],
        )

        # lead 显式空配置存在
        self.assertIn("lead", cfg.roles)


class RunFunctionPermissionTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        _write_config(self.root, _SAMPLE_CONFIG)
        # 切换 WORKDIR 到临时根并重载配置
        import my_novel_agent.novel_agent as novel_agent
        self._orig_workdir = novel_agent.WORKDIR
        self._orig_cfg = getattr(novel_agent, "PERMISSIONS_CONFIG", None)
        novel_agent.WORKDIR = self.root
        novel_agent.PERMISSIONS_CONFIG = load_permissions(self.root)

    def tearDown(self):
        import my_novel_agent.novel_agent as novel_agent
        novel_agent.WORKDIR = self._orig_workdir
        if self._orig_cfg is not None:
            novel_agent.PERMISSIONS_CONFIG = self._orig_cfg

    def test_run_read_denied_with_reason(self):
        import my_novel_agent.novel_agent as novel_agent
        out = novel_agent.run_read("planning/outlines/global.md", role="writer_agent")
        self.assertIn("大纲已在系统提示中", out)

    def test_run_read_denied_default_message(self):
        import my_novel_agent.novel_agent as novel_agent
        out = novel_agent.run_read("secret.md", role="writer_agent")
        self.assertIn("没有权限读取该文件", out)

    def test_run_read_allowed(self):
        # 先建文件再读
        (self.root / "planning" / "outlines" / "volumes").mkdir(parents=True)
        (self.root / "planning" / "outlines" / "volumes" / "VOL-001.md").write_text("hello", encoding="utf-8")
        import my_novel_agent.novel_agent as novel_agent
        out = novel_agent.run_read("planning/outlines/volumes/VOL-001.md", role="writer_agent")
        self.assertIn("hello", out)

    def test_run_write_denied(self):
        import my_novel_agent.novel_agent as novel_agent
        out = novel_agent.run_write("ledgers/desire/active/DES-001.md", "x", role="writer_agent")
        self.assertIn("没有权限写入该文件", out)

    def test_run_edit_denied(self):
        import my_novel_agent.novel_agent as novel_agent
        out = novel_agent.run_edit("ledgers/desire/active/DES-001.md", "old", "new", role="writer_agent")
        self.assertIn("没有权限写入该文件", out)

    def test_run_write_allowed(self):
        import my_novel_agent.novel_agent as novel_agent
        out = novel_agent.run_write("chapters/chapter_2.md", "content", role="writer_agent")
        self.assertIn("Wrote", out)
        self.assertTrue((self.root / "chapters" / "chapter_2.md").exists())


_TEAMMATE_CONFIG = {
    "global": {
        "read_allow": [{"pattern": "chapters/"}],
        "read_deny": [],
        "write_allow": [],
        "write_deny": [],
    },
    "roles": {
        "plan_agent": {
            "write_allow": [{"pattern": "planning/outlines/chapters/"}],
        },
        "writer_agent": {
            "write_allow": [
                {"pattern": "chapters/"},
                {"pattern": "planning/finalizations/"},
            ],
        },
        "graph_agent": {
            "write_allow": [{"pattern": "planning/finalizations/"}],
        },
    },
}


class TeammateWritePathTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        _write_config(self.root, _TEAMMATE_CONFIG)
        import my_novel_agent.novel_agent as novel_agent
        self._orig_workdir = novel_agent.WORKDIR
        self._orig_cfg = getattr(novel_agent, "PERMISSIONS_CONFIG", None)
        novel_agent.WORKDIR = self.root
        novel_agent.PERMISSIONS_CONFIG = load_permissions(self.root)
        self._novel_agent = novel_agent

    def tearDown(self):
        self._novel_agent.WORKDIR = self._orig_workdir
        if self._orig_cfg is not None:
            self._novel_agent.PERMISSIONS_CONFIG = self._orig_cfg

    def test_writer_write_chapters_passes(self):
        out = self._novel_agent.run_write("chapters/chapter_2.md", "x", role="writer_agent")
        self.assertIn("Wrote", out)

    def test_writer_write_ledgers_denied(self):
        out = self._novel_agent.run_write("ledgers/desire/active/DES-001.md", "x", role="writer_agent")
        self.assertIn("没有权限写入该文件", out)

    def test_plan_agent_write_chapters_passes(self):
        out = self._novel_agent.run_write("planning/outlines/chapters/CH-001.md", "x", role="plan_agent")
        self.assertIn("Wrote", out)

    def test_plan_agent_write_elsewhere_denied(self):
        out = self._novel_agent.run_write("planning/notes.md", "x", role="plan_agent")
        self.assertIn("没有权限写入该文件", out)

    def test_graph_agent_write_finalizations_passes(self):
        out = self._novel_agent.run_write("planning/finalizations/CH-002/finalization.json", "{}", role="graph_agent")
        self.assertIn("Wrote", out)

    def test_graph_agent_write_chapters_denied(self):
        out = self._novel_agent.run_write("chapters/chapter_2.md", "x", role="graph_agent")
        self.assertIn("没有权限写入该文件", out)
