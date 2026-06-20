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


import socket


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("localhost", 0))
        return s.getsockname()[1]


@dataclass
class Neo4jIsolation:
    """Neo4j 生产快照 + 临时实例隔离。

    setup: dump 生产 → 找空闲端口 + 临时 data 目录 → load dump → 起临时实例 → 返回临时凭证。
    teardown: 停临时实例 + 删临时 data 目录 + 删 dump 文件（幂等）。
    """

    prod_database: str
    neo4j_admin_bin: str
    neo4j_bin: str
    prod_uri: str
    prod_password: str
    _dump_path: Optional[Path] = None
    _tmp_data_dir: Optional[str] = None
    _tmp_port: Optional[int] = None
    _started: bool = False

    def setup(self) -> Dict[str, str]:
        self._dump_path = Path(tempfile.mkdtemp(prefix="eval-neo4j-dump-")) / "prod.dump"
        self._tmp_data_dir = tempfile.mkdtemp(prefix="eval-neo4j-data-")
        self._tmp_port = find_free_port()
        tmp_password = f"eval-{uuid.uuid4().hex[:8]}"

        # 1. dump 生产
        subprocess.run(
            [self.neo4j_admin_bin, "dump", "--database", self.prod_database, "--to", str(self._dump_path)],
            capture_output=True, text=True, check=True,
        )
        # 2. load 到临时 data 目录
        subprocess.run(
            [self.neo4j_admin_bin, "load", "--from", str(self._dump_path), "--database", self.prod_database, "--to-data-dir", self._tmp_data_dir],
            capture_output=True, text=True, check=True,
        )
        # 3. 起临时实例（指向临时 data 目录 + 临时端口）
        subprocess.run(
            [self.neo4j_bin, "start", "--data-dir", self._tmp_data_dir, "--port", str(self._tmp_port)],
            capture_output=True, text=True, check=True,
        )
        self._started = True

        return {
            "NEO4J_URI": f"bolt://localhost:{self._tmp_port}",
            "NEO4J_USERNAME": "neo4j",
            "NEO4J_PASSWORD": tmp_password,
            "NEO4J_DATABASE": self.prod_database,
        }

    def teardown(self):
        if self._started:
            try:
                subprocess.run([self.neo4j_bin, "stop"], capture_output=True, text=True, check=False)
            except Exception:
                pass
            self._started = False
        if self._tmp_data_dir and Path(self._tmp_data_dir).exists():
            shutil.rmtree(self._tmp_data_dir, ignore_errors=True)
        if self._dump_path and self._dump_path.exists():
            self._dump_path.unlink(missing_ok=True)
        self._tmp_data_dir = None
        self._dump_path = None
        self._tmp_port = None
