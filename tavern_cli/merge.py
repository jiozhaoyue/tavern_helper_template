"""Deterministic stack merge and schema hygiene engine for Entity-Centric Matrix (zero DB)."""
from __future__ import annotations

import re
from copy import deepcopy
from pathlib import Path
from typing import Any

import yaml

# Compound conjunctions forbidden in YAML key names (enforces atomic single-responsibility keys)
# Allows single lexical words like 参与 / 涉及 while blocking bundling conjunctions 与/和/及/或
COMPOUND_KEY_RE = re.compile(
    r"(?<!参)(?<!赋)(?<!给)与|(?<![涉普提触波惠顾])及|(?<![柔温附协融调中饱亲平和])和(?!解|谐|平|气|睦|缓)|或"
)


def load_yaml(path: Path) -> Any:
    if not path.is_file():
        return None
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if data is not None else {}


def dump_yaml(data: Any) -> str:
    return yaml.safe_dump(
        data,
        allow_unicode=True,
        sort_keys=False,
        width=120,
        default_flow_style=False,
    )


def merge_values(base: Any, patch: Any, *, source: str = "", prov: dict | None = None, prefix: str = "") -> Any:
    """Recursive dict merge; list default append with $replace/$remove/$append; null deletes."""
    if patch is None:
        if prov is not None and prefix:
            prov[prefix] = f"{source} (disabled/null)"
        return None

    if isinstance(patch, dict) and "$disable" in patch and patch["$disable"]:
        if prov is not None and prefix:
            prov[prefix] = f"{source} ($disable)"
        return None

    if isinstance(base, list):
        if isinstance(patch, dict):
            if "$replace" in patch:
                if prov is not None and prefix:
                    prov[prefix] = f"{source} ($replace)"
                return deepcopy(patch["$replace"])
            res = deepcopy(base)
            if "$remove" in patch:
                rem = set(patch["$remove"])
                res = [x for x in res if x not in rem]
            if "$append" in patch:
                for x in patch["$append"]:
                    if x not in res:
                        res.append(deepcopy(x))
            if prov is not None and prefix:
                prov[prefix] = f"{source} (list-op)"
            return res
        if isinstance(patch, list):
            res = deepcopy(base)
            for x in patch:
                if x not in res:
                    res.append(deepcopy(x))
            if prov is not None and prefix:
                prov[prefix] = f"{source} (+append)"
            return res

    if isinstance(base, dict) and isinstance(patch, dict):
        res = deepcopy(base)
        for k, v in patch.items():
            sub_key = f"{prefix}.{k}" if prefix else str(k)
            if v is None or (isinstance(v, dict) and v.get("$disable")):
                res.pop(k, None)
                if prov is not None:
                    prov[sub_key] = f"{source} (removed)"
            elif k in res:
                merged = merge_values(res[k], v, source=source, prov=prov, prefix=sub_key)
                if merged is None:
                    res.pop(k, None)
                else:
                    res[k] = merged
            else:
                res[k] = deepcopy(v)
                if prov is not None:
                    prov[sub_key] = source
        return res

    if prov is not None and prefix:
        prov[prefix] = source
    return deepcopy(patch)


def sync_schema_dict(schema: Any, target: Any) -> tuple[Any, list[str]]:
    """Non-destructively add missing keys from schema into target (never overwrite filled values)."""
    added: list[str] = []
    if not isinstance(schema, dict):
        return (deepcopy(schema) if target is None else target), added
    if not isinstance(target, dict):
        return deepcopy(schema), ["<root>"]
    res = deepcopy(target)
    for k, sv in schema.items():
        if k not in res:
            res[k] = deepcopy(sv)
            added.append(k)
        elif isinstance(sv, dict) and isinstance(res[k], dict):
            sub_res, sub_added = sync_schema_dict(sv, res[k])
            res[k] = sub_res
            added.extend(f"{k}.{sa}" for sa in sub_added)
    return res, added


def check_schema_dict(schema: Any, target: Any, prefix: str = "") -> list[str]:
    missing: list[str] = []
    if not isinstance(schema, dict):
        return missing
    if not isinstance(target, dict):
        return [prefix or "<root>"]
    for k, sv in schema.items():
        path = f"{prefix}.{k}" if prefix else k
        if k not in target:
            missing.append(path)
        elif isinstance(sv, dict):
            missing.extend(check_schema_dict(sv, target[k], path))
    return missing


def find_extra_keys(schema: Any, target: Any, prefix: str = "") -> list[str]:
    """Return any keys present in target that are not declared in schema (open dicts `{}` allow subkeys)."""
    extras: list[str] = []
    if not isinstance(schema, dict) or not schema:
        return extras
    if not isinstance(target, dict):
        return extras
    for k, tv in target.items():
        path = f"{prefix}.{k}" if prefix else str(k)
        if k not in schema:
            extras.append(path)
        elif isinstance(schema[k], dict) and schema[k] and isinstance(tv, dict):
            extras.extend(find_extra_keys(schema[k], tv, path))
    return extras


def find_compound_keys(obj: Any, prefix: str = "") -> list[str]:
    """Reject YAML mapping keys containing conjunctions (与/和/及/或)."""
    hits: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            ks = str(k)
            full = f"{prefix}.{ks}" if prefix else ks
            if COMPOUND_KEY_RE.search(ks):
                hits.append(full)
            hits.extend(find_compound_keys(v, full))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            if isinstance(item, dict):
                hits.extend(find_compound_keys(item, f"{prefix}[{idx}]"))
    return hits
