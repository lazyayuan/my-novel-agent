"""trace_logging.py 单元测试"""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from trace_logging import TraceLogger


class TestTraceLoggerInit(unittest.TestCase):
    """TraceLogger 初始化测试"""

    def test_disabled_by_default(self):
        """默认禁用"""
        with tempfile.TemporaryDirectory() as tmpdir:
            logger = TraceLogger(log_dir=tmpdir)
            self.assertFalse(logger.enabled)

    def test_enabled_via_parameter(self):
        """通过参数启用"""
        with tempfile.TemporaryDirectory() as tmpdir:
            logger = TraceLogger(enabled=True, log_dir=tmpdir)
            self.assertTrue(logger.enabled)

    def test_enabled_via_env_var(self):
        """通过环境变量启用"""
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.dict(os.environ, {"NOVEL_AGENT_TRACE": "1"}):
                logger = TraceLogger(log_dir=tmpdir)
                self.assertTrue(logger.enabled)

    def test_log_dir_created(self):
        """启用时创建日志目录"""
        with tempfile.TemporaryDirectory() as tmpdir:
            log_dir = os.path.join(tmpdir, "traces")
            logger = TraceLogger(enabled=True, log_dir=log_dir)
            self.assertTrue(os.path.exists(log_dir))


if __name__ == "__main__":
    unittest.main()
