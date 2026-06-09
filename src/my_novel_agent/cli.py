"""Entry point for the novel-agent CLI command."""

import os
import sys


def main():
    # Ensure project root is on sys.path so s_full and its dependencies
    # (all root-level .py files) are importable.
    project_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if project_root not in sys.path:
        sys.path.insert(0, project_root)

    from s_full import main as s_full_main
    s_full_main()
