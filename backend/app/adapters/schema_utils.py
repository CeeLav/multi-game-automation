"""Convert ok-script task metadata into unified UI field schemas."""

from __future__ import annotations

from typing import Any


def safe_json(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (list, tuple)):
        return [safe_json(v) for v in value]
    if isinstance(value, dict):
        return {str(k): safe_json(v) for k, v in value.items()}
    return str(value)


def build_fields_schema(
    default_config: dict[str, Any] | None,
    config_type: dict[str, Any] | None,
    config_description: dict[str, Any] | None,
    labels: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    default_config = default_config or {}
    config_type = config_type or {}
    config_description = config_description or {}
    labels = labels or {}

    fields: list[dict[str, Any]] = []
    for key, raw_default in default_config.items():
        skey = str(key)
        if skey.startswith("_"):
            continue
        ctype = config_type.get(key) or {}
        if not isinstance(ctype, dict):
            ctype = {}
        desc = config_description.get(key, "")
        if not isinstance(desc, str):
            desc = str(desc)

        kind = str(ctype.get("type", "")).strip().lower()
        options = ctype.get("options")
        sub_configs = ctype.get("sub_configs")

        if kind == "drop_down":
            field_type = "select"
        elif kind == "multi_selection":
            field_type = "multi_select"
        elif kind in ("text_edit", "multiline"):
            field_type = "text"
        elif kind == "list":
            field_type = "list"
        elif isinstance(raw_default, bool):
            field_type = "boolean"
        elif isinstance(raw_default, int):
            field_type = "integer"
        elif isinstance(raw_default, float):
            field_type = "number"
        elif isinstance(raw_default, list):
            field_type = "list"
        elif isinstance(raw_default, dict):
            field_type = "json"
        else:
            field_type = "string"

        field: dict[str, Any] = {
            "key": skey,
            "label": str(labels.get(skey, skey)),
            "field_type": field_type,
            "default": safe_json(raw_default),
            "description": desc,
        }
        if isinstance(options, (list, tuple)):
            field["options"] = [safe_json(o) for o in options]
        if isinstance(sub_configs, dict):
            field["sub_configs"] = {
                str(k): [str(item) for item in (v or [])]
                for k, v in sub_configs.items()
                if isinstance(v, (list, tuple))
            }
        if "min" in ctype:
            field["min"] = ctype["min"]
        if "max" in ctype:
            field["max"] = ctype["max"]
        fields.append(field)

    return fields
