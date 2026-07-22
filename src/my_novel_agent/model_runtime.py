#!/usr/bin/env python3
"""Runtime model registry helpers."""

from __future__ import annotations

import json
import math
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional


class ModelConfigError(RuntimeError):
    """Raised when runtime model configuration is invalid."""


DEFAULT_MAX_OUTPUT_TOKENS = 16000


@dataclass(frozen=True)
class ModelEntry:
    id: str
    context_window: Optional[int]
    label: str = ""
    max_output_tokens: int = DEFAULT_MAX_OUTPUT_TOKENS


class ModelRuntime:
    """Load, validate, and switch active model for the runtime session."""

    def __init__(
        self,
        workdir: Path,
        *,
        env_model_id: str | None = None,
        config_relpath: str = "config/models.json",
        package_dir: Path | None = None,
    ):
        self.workdir = Path(workdir)
        self.config_path = self.workdir / config_relpath
        self._package_config_path = (Path(package_dir) / config_relpath) if package_dir else None
        self._env_model_id = str(env_model_id if env_model_id is not None else os.getenv("MODEL_ID", "")).strip()
        self._has_registry = False
        self._models: dict[str, ModelEntry] = {}
        self._ordered_ids: list[str] = []
        self._default_model_id = ""
        self._active_model_id = ""
        self._registry_raw: dict | None = None
        self._subagent_token_budgets: dict[str, int] | None = None
        self.reload()

    def reload(self):
        # 双层查找：workdir 优先 → 包目录兜底
        config_path = self.config_path
        if not config_path.exists() and self._package_config_path and self._package_config_path.exists():
            config_path = self._package_config_path

        if config_path.exists():
            data = self._load_registry_file(config_path)
            self._load_from_registry_data(data)
            self._registry_raw = data
            self._has_registry = True
            return

        if not self._env_model_id:
            # 进入"无模型"状态，不 crash
            self._models = {}
            self._ordered_ids = []
            self._default_model_id = ""
            self._active_model_id = ""
            self._registry_raw = None
            self._has_registry = False
            self._subagent_token_budgets = None
            return

        fallback = ModelEntry(id=self._env_model_id, context_window=None, label="")
        self._models = {fallback.id: fallback}
        self._ordered_ids = [fallback.id]
        self._default_model_id = fallback.id
        self._active_model_id = fallback.id
        self._registry_raw = None
        self._has_registry = False
        self._subagent_token_budgets = None

    def has_model(self) -> bool:
        """Return True if any model is configured (env or registry)."""
        return bool(self._active_model_id)

    def has_registry(self) -> bool:
        return self._has_registry

    def active_model_id(self) -> str:
        return self._active_model_id

    def default_model_id(self) -> str:
        return self._default_model_id

    def active_model_config(self) -> dict:
        return self.model_config(self._active_model_id)

    def model_config(self, model_id: str) -> dict:
        entry = self._models.get(str(model_id))
        if entry is None:
            raise ModelConfigError(f"Model '{model_id}' is not configured")
        return {
            "id": entry.id,
            "label": entry.label,
            "context_window": entry.context_window,
            "max_output_tokens": entry.max_output_tokens,
        }

    def available_models(self) -> list[dict]:
        rows = []
        for model_id in self._ordered_ids:
            rows.append(self.model_config(model_id))
        return rows

    def subagent_token_budget(self, profile: str) -> int | None:
        budgets = self._subagent_token_budgets
        if not isinstance(budgets, dict):
            return None
        key = str(profile or "").strip()
        if key in budgets:
            return int(budgets[key])
        default_budget = budgets.get("default")
        if isinstance(default_budget, int):
            return int(default_budget)
        return None

    def switch_model(self, model_id: str):
        target = str(model_id or "").strip()
        if not target:
            raise ModelConfigError("Model ID is required")
        if target not in self._models:
            raise ModelConfigError(f"Unknown model: {target}")
        if not self._has_registry:
            raise ModelConfigError("/model use requires config/models.json")

        raw = dict(self._registry_raw or {})
        raw["default_model"] = target
        self._atomic_write_json(self.config_path, raw)

        self._default_model_id = target
        self._active_model_id = target
        self._registry_raw = raw

    def render_status(self) -> str:
        lines = ["Model Runtime"]
        lines.append(f"- source: {'config/models.json' if self._has_registry else 'env MODEL_ID'}")
        lines.append(f"- active: {self._active_model_id}")
        lines.append(f"- default: {self._default_model_id}")
        if not self._has_registry:
            lines.append("- configured models: (none; fallback mode)")
            return "\n".join(lines)

        lines.append("- configured models:")
        for row in self.available_models():
            tags = []
            if row["id"] == self._active_model_id:
                tags.append("active")
            if row["id"] == self._default_model_id:
                tags.append("default")
            tag_text = f" [{'|'.join(tags)}]" if tags else ""
            label = f" ({row['label']})" if row.get("label") else ""
            window = row.get("context_window")
            lines.append(f"  - {row['id']}{label}: context_window={window}{tag_text}")
        return "\n".join(lines)

    @staticmethod
    def _load_registry_file(path: Path) -> dict:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise ModelConfigError(f"Failed to parse {path}: {exc}") from exc
        if not isinstance(data, dict):
            raise ModelConfigError(f"{path} must be a JSON object")
        return data

    def _load_from_registry_data(self, data: dict):
        models_raw = data.get("models")
        if not isinstance(models_raw, list) or not models_raw:
            raise ModelConfigError("config/models.json: 'models' must be a non-empty array")

        models: dict[str, ModelEntry] = {}
        ordered_ids: list[str] = []
        for index, item in enumerate(models_raw):
            if not isinstance(item, dict):
                raise ModelConfigError(f"config/models.json: models[{index}] must be an object")
            model_id = str(item.get("id", "")).strip()
            if not model_id:
                raise ModelConfigError(f"config/models.json: models[{index}].id is required")
            if model_id in models:
                raise ModelConfigError(f"config/models.json: duplicate model id '{model_id}'")
            context_window = item.get("context_window")
            if not isinstance(context_window, int) or context_window <= 0:
                raise ModelConfigError(
                    f"config/models.json: models[{index}].context_window must be a positive integer"
                )
            label = str(item.get("label", "") or "")
            raw_mot = item.get("max_output_tokens")
            if raw_mot is None:
                max_output_tokens = DEFAULT_MAX_OUTPUT_TOKENS
            elif isinstance(raw_mot, int) and raw_mot > 0:
                max_output_tokens = raw_mot
            else:
                raise ModelConfigError(
                    f"config/models.json: models[{index}].max_output_tokens must be a positive integer"
                )
            models[model_id] = ModelEntry(
                id=model_id,
                context_window=context_window,
                label=label,
                max_output_tokens=max_output_tokens,
            )
            ordered_ids.append(model_id)

        default_model = str(data.get("default_model", "")).strip()
        if not default_model:
            raise ModelConfigError("config/models.json: 'default_model' is required")
        if default_model not in models:
            raise ModelConfigError(
                "config/models.json: 'default_model' must reference a model id from 'models'"
            )

        budgets = self._parse_subagent_token_budgets(data.get("subagent_token_budgets"))

        self._models = models
        self._ordered_ids = ordered_ids
        self._default_model_id = default_model
        self._active_model_id = default_model
        self._subagent_token_budgets = budgets

    @staticmethod
    def _parse_subagent_token_budgets(raw) -> dict[str, int] | None:
        if raw is None:
            return None
        if not isinstance(raw, dict):
            raise ModelConfigError("config/models.json: 'subagent_token_budgets' must be an object")

        allowed_keys = {"default", "Explore", "general-purpose", "graph_agent"}
        unknown_keys = sorted(str(key) for key in raw.keys() if str(key) not in allowed_keys)
        if unknown_keys:
            raise ModelConfigError(
                "config/models.json: 'subagent_token_budgets' has unknown key(s): "
                + ", ".join(unknown_keys)
            )

        if "default" not in raw:
            raise ModelConfigError("config/models.json: 'subagent_token_budgets.default' is required")

        budgets: dict[str, int] = {}
        for key in ("default", "Explore", "general-purpose", "graph_agent"):
            if key not in raw:
                continue
            value = raw.get(key)
            if not isinstance(value, int) or value <= 0:
                raise ModelConfigError(
                    f"config/models.json: 'subagent_token_budgets.{key}' must be a positive integer"
                )
            budgets[key] = int(value)
        return budgets

    @staticmethod
    def _atomic_write_json(path: Path, payload: dict):
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp_fd = None
        tmp_path = None
        try:
            tmp_fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
            tmp_path = Path(tmp_name)
            with os.fdopen(tmp_fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
                handle.write("\n")
            tmp_fd = None
            os.replace(tmp_path, path)
            tmp_path = None
        except Exception as exc:
            raise ModelConfigError(f"Failed to persist model config: {exc}") from exc
        finally:
            if tmp_fd is not None:
                try:
                    os.close(tmp_fd)
                except OSError:
                    pass
            if tmp_path is not None and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

    @staticmethod
    def fetch_models_from_api(base_url: str, api_key: str) -> str | list[str]:
        """Fetch available models from the API endpoint.

        Tries two URL patterns:
        1. {base_url}/v1/models
        2. {base_url without trailing path}/v1/models (strips /anthropic etc.)

        Returns a list of model IDs on success, or an error string on failure.
        """
        import urllib.request
        import urllib.error

        base = base_url.rstrip("/")
        urls = [f"{base}/v1/models"]
        # Try stripping last path segment (e.g. /anthropic -> /v1/models)
        if "/" in base:
            shorter = base.rsplit("/", 1)[0]
            urls.append(f"{shorter}/v1/models")

        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        }

        for url in urls:
            try:
                req = urllib.request.Request(url, headers=headers, method="GET")
                with urllib.request.urlopen(req, timeout=15) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
            except Exception:
                continue

            # Parse response — could be {"data": [{"id": ...}]} or {"models": [...]}
            items = body.get("data") or body.get("models") or []
            ids = []
            for item in items:
                mid = item.get("id") if isinstance(item, dict) else str(item)
                if mid:
                    ids.append(mid)
            if ids:
                ids.sort()
                return ids

        return "无法获取模型列表，请检查 ANTHROPIC_BASE_URL 和 ANTHROPIC_API_KEY 是否正确。"

    def save_model_from_setup(self, model_id: str, context_window: int = 200000) -> str:
        """Create or update config/models.json with the selected model."""
        if self.config_path.exists() and self._has_registry:
            # Add to existing config
            raw = dict(self._registry_raw or {})
            models_list = raw.get("models", [])
            existing_ids = {m.get("id") for m in models_list if isinstance(m, dict)}
            if model_id not in existing_ids:
                models_list.append({
                    "id": model_id,
                    "context_window": context_window,
                    "label": "",
                })
                raw["models"] = models_list
            raw["default_model"] = model_id
        else:
            # Create new config
            raw = {
                "default_model": model_id,
                "models": [
                    {
                        "id": model_id,
                        "context_window": context_window,
                        "label": "",
                    }
                ],
            }

        self._atomic_write_json(self.config_path, raw)
        # Reload to pick up new config
        self.reload()
        return f"✅ 已保存模型配置到 {self.config_path}\n当前使用模型: {self._active_model_id}"


def execute_model_command(runtime: ModelRuntime, command: str) -> tuple[bool, str]:
    """Handle `/model` and `/model use <model_id>` command forms."""
    text = str(command or "").strip()
    if text == "/model":
        return True, runtime.render_status()

    parts = text.split()
    if len(parts) == 3 and parts[0] == "/model" and parts[1] == "use":
        target = parts[2].strip()
        if not target:
            return False, "Usage: /model use <model_id>"
        try:
            runtime.switch_model(target)
        except ModelConfigError as exc:
            return False, str(exc)
        return True, f"Model switched to '{runtime.active_model_id()}'."

    return False, "Usage: /model | /model use <model_id>"


def _is_cjk(char: str) -> bool:
    codepoint = ord(char)
    return (
        0x3400 <= codepoint <= 0x4DBF
        or 0x4E00 <= codepoint <= 0x9FFF
        or 0xF900 <= codepoint <= 0xFAFF
        or 0x3040 <= codepoint <= 0x30FF
        or 0xAC00 <= codepoint <= 0xD7AF
    )


def _payload_units(payload) -> int:
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    ascii_chars = 0
    cjk_chars = 0
    other_chars = 0
    for ch in text:
        if ord(ch) < 128:
            ascii_chars += 1
        elif _is_cjk(ch):
            cjk_chars += 1
        else:
            other_chars += 1
    token_estimate = (ascii_chars / 4.0) + (cjk_chars / 1.5) + (other_chars / 2.0)
    # Keep a small conservative margin to reduce under-estimation drift.
    return max(1, int(math.ceil(token_estimate + 8)))


class ContextUsageTracker:
    """Track request-level context estimates and task-level usage totals."""

    def __init__(self):
        self._previous_payload_units: int | None = None
        self._previous_actual_input_tokens: int | None = None
        self._previous_model_id: str | None = None
        self._calibration_ratio = 1.0
        self._request_count = 0
        self._input_tokens = 0
        self._output_tokens = 0
        self._cache_creation_input_tokens = 0
        self._cache_read_input_tokens = 0
        self._last_context_input_tokens: int | None = None
        self._last_context_used_ratio: float | None = None

    def estimate(
        self,
        payload: dict,
        *,
        model_id: str,
        context_window: int | None,
        max_output_tokens: int,
    ) -> dict:
        payload_units = _payload_units(payload)
        input_estimate = self._estimate_input_tokens(payload_units=payload_units, model_id=str(model_id or ""))
        used_ratio = None
        remaining_tokens = None
        projected_ratio = None
        if isinstance(context_window, int) and context_window > 0:
            used_ratio = float(input_estimate) / float(context_window)
            remaining_tokens = max(0, int(context_window) - int(input_estimate))
            projected_ratio = float(input_estimate + int(max_output_tokens)) / float(context_window)
        return {
            "payload_units": payload_units,
            "input_estimate": input_estimate,
            "used_ratio": used_ratio,
            "remaining_tokens": remaining_tokens,
            "projected_ratio": projected_ratio,
        }

    def record_response(
        self,
        *,
        payload_units: int,
        model_id: str,
        usage: dict | None,
        context_window: int | None,
    ) -> dict:
        usage = usage or {}
        input_tokens = _as_int(usage.get("input_tokens"))
        output_tokens = _as_int(usage.get("output_tokens"))
        cache_create = _as_int(usage.get("cache_creation_input_tokens"))
        cache_read = _as_int(usage.get("cache_read_input_tokens"))

        self._request_count += 1
        self._input_tokens += input_tokens
        self._output_tokens += output_tokens
        self._cache_creation_input_tokens += cache_create
        self._cache_read_input_tokens += cache_read

        if input_tokens > 0:
            units = max(1, int(payload_units))
            self._previous_payload_units = units
            self._previous_actual_input_tokens = input_tokens
            self._previous_model_id = str(model_id or "")
            self._calibration_ratio = float(input_tokens) / float(units)
            self._last_context_input_tokens = input_tokens + cache_read + cache_create
            if isinstance(context_window, int) and context_window > 0:
                self._last_context_used_ratio = float(input_tokens + cache_read + cache_create) / float(context_window)
            else:
                self._last_context_used_ratio = None

        return {
            "input_tokens": input_tokens if input_tokens > 0 else None,
            "output_tokens": output_tokens if output_tokens > 0 else None,
            "cache_creation_input_tokens": cache_create,
            "cache_read_input_tokens": cache_read,
        }

    def summary(self) -> dict:
        return {
            "request_count": self._request_count,
            "input_tokens": self._input_tokens,
            "output_tokens": self._output_tokens,
            "cache_creation_input_tokens": self._cache_creation_input_tokens,
            "cache_read_input_tokens": self._cache_read_input_tokens,
            "last_context_input_tokens": self._last_context_input_tokens,
            "last_context_used_ratio": self._last_context_used_ratio,
        }

    def _estimate_input_tokens(self, *, payload_units: int, model_id: str) -> int:
        if (
            self._previous_payload_units is not None
            and self._previous_actual_input_tokens is not None
            and self._previous_model_id == model_id
        ):
            prev_units = self._previous_payload_units
            prev_actual = self._previous_actual_input_tokens
            ratio = self._calibration_ratio if self._calibration_ratio > 0 else 1.0
            if payload_units >= prev_units:
                delta_units = payload_units - prev_units
                return int(prev_actual + math.ceil(delta_units * ratio))
            return max(1, int(math.ceil(payload_units * ratio)))
        return payload_units


def _as_int(value) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 0
    return max(0, number)
