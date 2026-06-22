# Final Fix Report

## Fixes Applied

### C1: Teammate `read_file` bypasses role-based permissions

**File:** `s_full.py`

**Problem:** When a teammate called `read_file`, the request fell through to `TOOL_HANDLERS` which used `role="lead"` internally, bypassing the teammate's permission constraints.

**Fix:** Added `_read_file_for_member` method (mirroring `_write_file_for_member` / `_edit_file_for_member`) that calls `run_read(..., role=name)`. Added a `read_file` dispatch case in `_dispatch_tool` before the `TOOL_HANDLERS` fallthrough, matching the existing pattern for `write_file` and `edit_file`.

### I2: Subagent delegated `read_file` defaults to `role="lead"`

**File:** `s_full.py`

**Problem:** The subagent `read_file` lambda called `run_read()` directly without passing the caller's role, defaulting to `"lead"`.

**Fix:** Added `_delegated_read` helper function (matching `_delegated_write` / `_delegated_edit`) that gates through `_read_file_for_member` when the caller is a fixed teammate, and updated the `sub_handlers["read_file"]` lambda to use it.

### I1: Document `agent_name` coupling with permission role key

**File:** `prompt_runtime.py`

**Problem:** `_render_permissions` passes `agent_name` directly as the role to `describe_permissions()`, but the coupling between `agent_name` and permissions.json role keys was undocumented.

**Fix:** Added a comment explaining the coupling: `agent_name` must match a role key in `permissions.json`, and a mismatch silently produces an empty permissions list.

## Test Results

- Command: `python -m unittest tests.test_permissions tests.test_teammate_policy tests.test_lead_tool_wiring -v`
- Result: 59 tests, all passed
