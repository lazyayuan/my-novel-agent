"""评测隔离：git worktree + Neo4j dump/临时实例 + 文件复制。"""

import os
import re
import shutil
import subprocess
import tempfile
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Optional


@dataclass
class WorktreeIsolation:
    """git worktree 文件系统隔离 + .env 凭证注入。

    setup: 在 worktree_root 下创建临时 worktree（--detach HEAD），复制 .env 并覆盖 Neo4j 凭证。
    teardown: 移除 worktree（幂等）。
    """

    repo_root: Path
    worktree_root: Path
    neo4j_overrides: Dict[str, str] = field(default_factory=dict)
    _worktree_path: Optional[Path] = field(default=None, repr=False)

    def _run_git(self, *args, cwd: Path = None) -> subprocess.CompletedProcess:
        return subprocess.run(["git", *args], cwd=cwd or self.repo_root, capture_output=True, text=True)

    def setup(self) -> Path:
        self.worktree_root.mkdir(parents=True, exist_ok=True)
        name = f"eval-wt-{uuid.uuid4().hex[:8]}"
        self._worktree_path = self.worktree_root / name
        result = self._run_git("worktree", "add", "--detach", str(self._worktree_path), "HEAD")
        if result.returncode != 0:
            raise RuntimeError(f"git worktree add failed: {result.stderr}")
        self._patch_env()
        return self._worktree_path

    def _patch_env(self):
        env_path = self._worktree_path / ".env"
        if not env_path.exists():
            src = self.repo_root / ".env"
            if src.exists():
                shutil.copy(src, env_path)
            else:
                env_path.write_text("", encoding="utf-8")
        if not self.neo4j_overrides:
            return
        content = env_path.read_text(encoding="utf-8")
        for key, val in self.neo4j_overrides.items():
            pattern = re.compile(rf"^{re.escape(key)}=.*$", re.MULTILINE)
            if pattern.search(content):
                content = pattern.sub(f"{key}={val}", content)
            else:
                content = content.rstrip("\n") + f"\n{key}={val}\n"
        env_path.write_text(content, encoding="utf-8")

    def teardown(self):
        if self._worktree_path is None:
            return
        result = self._run_git("worktree", "remove", "--force", str(self._worktree_path))
        # 幂等：worktree 已不在则 returncode != 0，忽略
        if result.returncode != 0 and not self._worktree_path.exists():
            pass
        self._run_git("worktree", "prune")
        self._worktree_path = None
