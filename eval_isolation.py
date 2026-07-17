"""评测隔离：git worktree + Neo4j dump/临时实例 + 文件复制。"""

import os
import re
import shutil
import subprocess
import tempfile
import uuid
from dataclasses import dataclass, field
from datetime import datetime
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
        return subprocess.run(["git", *args], cwd=cwd or self.repo_root,
                              capture_output=True, text=True, encoding="utf-8", errors="replace")

    def setup(self) -> Path:
        self.worktree_root.mkdir(parents=True, exist_ok=True)
        name = f"eval-wt-{datetime.now().strftime('%Y%m%d-%H%M%S')}.trace"
        self._worktree_path = self.worktree_root / name
        result = self._run_git("worktree", "add", "--detach", str(self._worktree_path), "HEAD")
        if result.returncode != 0:
            raise RuntimeError(f"git worktree add failed: {result.stderr}")
        self._patch_env()
        self._copy_uncommitted_work()
        return self._worktree_path

    def _copy_uncommitted_work(self):
        """复制未提交的工作产物（章节、账本、角色卡、规划、配置）到 worktree。"""
        for dirname in ("chapters", "ledgers", "characters", "planning", "config"):
            src = self.repo_root / dirname
            if src.exists():
                dst = self._worktree_path / dirname
                shutil.copytree(src, dst, dirs_exist_ok=True)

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
    """Neo4j 隔离：支持 Docker 容器模式和本地模式。

    Docker 模式（docker_container 非空）：
      setup:   stop → dump 快照 → start（返回原始凭证，测试直接跑在生产实例上）
      teardown: stop → load 快照 → start（恢复原始状态）

    本地模式（原有行为）：
      setup:   dump 生产 → load 到临时 data 目录 → 起临时实例
      teardown: 停临时实例 → 删临时数据
    """

    prod_database: str
    neo4j_admin_bin: str
    neo4j_bin: str
    prod_uri: str
    prod_password: str
    docker_container: str = ""  # Docker 容器名，非空则走 Docker 模式
    docker_image: str = "neo4j:5"  # Docker 模式下临时操作容器镜像
    _dump_path: Optional[Path] = field(default=None, repr=False)
    _tmp_data_dir: Optional[str] = field(default=None, repr=False)
    _tmp_port: Optional[int] = field(default=None, repr=False)
    _started: bool = field(default=False, repr=False)

    @property
    def _is_docker(self) -> bool:
        return bool(self.docker_container)

    def _docker_exec(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        """在 Docker 容器内执行命令。"""
        return subprocess.run(
            ["docker", "exec", self.docker_container, *args],
            capture_output=True, text=True, check=check, encoding="utf-8", errors="replace",
        )

    def _docker_run_with_volumes(self, cmd: str, check: bool = True) -> subprocess.CompletedProcess:
        """启动临时容器共享数据卷执行命令。"""
        return subprocess.run(
            ["docker", "run", "--rm", "--volumes-from", self.docker_container,
             self.docker_image, "sh", "-c", cmd],
            capture_output=True, text=True, check=check, encoding="utf-8", errors="replace",
        )

    def _docker_stop(self):
        subprocess.run(["docker", "stop", self.docker_container],
                       capture_output=True, text=True, check=True, encoding="utf-8", errors="replace")

    def _docker_start(self):
        subprocess.run(["docker", "start", self.docker_container],
                       capture_output=True, text=True, check=True, encoding="utf-8", errors="replace")

    # -- Docker 模式 --

    def _setup_docker(self) -> Dict[str, str]:
        """Docker 模式：dump 生产快照，返回原始凭证。"""
        # 用字符串而非 Path，避免 Windows 路径分隔符被带入 Linux 容器
        self._dump_path = f"/data/eval-snapshot-{uuid.uuid4().hex[:8]}"
        self._started = True

        # stop → dump → start
        self._docker_stop()
        self._docker_run_with_volumes(
            f"mkdir -p {self._dump_path} && "
            f"neo4j-admin database dump {self.prod_database} --to-path={self._dump_path}"
        )
        self._docker_start()

        # 返回原始凭证（测试直接跑在生产实例上，teardown 会恢复）
        return {
            "NEO4J_URI": self.prod_uri,
            "NEO4J_USERNAME": "neo4j",
            "NEO4J_PASSWORD": self.prod_password,
            "NEO4J_DATABASE": self.prod_database,
        }

    def _teardown_docker(self):
        """Docker 模式：从快照恢复生产数据库。"""
        if not self._started or not self._dump_path:
            return
        try:
            self._docker_stop()
            self._docker_run_with_volumes(
                f"neo4j-admin database load {self.prod_database} "
                f"--from-path={self._dump_path} --overwrite-destination"
            )
            self._docker_start()
        finally:
            # 清理快照目录
            try:
                self._docker_run_with_volumes(f"rm -rf {self._dump_path}", check=False)
            except Exception:
                pass
            self._dump_path = None
            self._started = False

    # -- 本地模式 --

    def _setup_local(self) -> Dict[str, str]:
        """本地模式：dump → load 到临时目录 → 起临时实例。"""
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

    def _teardown_local(self):
        """本地模式：停临时实例 + 清理数据。"""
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

    # -- 公共接口 --

    def setup(self) -> Dict[str, str]:
        if self._is_docker:
            return self._setup_docker()
        return self._setup_local()

    def teardown(self):
        if self._is_docker:
            self._teardown_docker()
        else:
            self._teardown_local()
