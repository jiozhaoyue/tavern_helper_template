"""Human-readable Markdown exporter built directly on native StageDog bundles (zero project hardcoding)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

DOMAIN_ORDER: tuple[str, ...] = ("mechanics", "characters", "relations", "locations", "events")
DOMAIN_TITLES: dict[str, str] = {
    "mechanics": "一、世界观与核心机制",
    "characters": "二、主角与人物档案",
    "relations": "三、人物关系网",
    "locations": "四、核心舞台与据点",
    "events": "五、主线与外传时间线",
}
_YAML_FENCE_RE = re.compile(r"^```yaml\s*\n(.*?)\n```\s*$", re.DOTALL)


def _is_empty(val: Any) -> bool:
    if val is None:
        return True
    if isinstance(val, str):
        return not val.strip()
    if isinstance(val, (list, tuple, set)):
        return all(_is_empty(v) for v in val)
    if isinstance(val, dict):
        return all(_is_empty(v) for v in val.values())
    return False


def _demote_headings(md: str, shift: int) -> str:
    out_lines: list[str] = []
    for line in md.splitlines():
        m = re.match(r"^(#{1,6})\s+(.*)$", line)
        if m:
            new_lvl = min(6, len(m.group(1)) + shift)
            out_lines.append(f"{'#' * new_lvl} {m.group(2)}")
        else:
            out_lines.append(line)
    return "\n".join(out_lines)


def _render_value(val: Any, *, level: int = 4, indent: int = 0) -> list[str]:
    lines: list[str] = []
    if _is_empty(val):
        return lines

    if isinstance(val, str):
        text = val.strip()
        if "\n" in text:
            lines.append(_demote_headings(text, shift=max(0, level - 1)))
        else:
            lines.append(text)
        return lines

    if isinstance(val, (int, float, bool)):
        lines.append(str(val))
        return lines

    if isinstance(val, list):
        prefix = "  " * indent
        for item in val:
            if _is_empty(item):
                continue
            if isinstance(item, dict):
                parts = []
                for k, v in item.items():
                    if not _is_empty(v):
                        parts.append(f"**{k}**：{v}" if not isinstance(v, (dict, list)) else f"**{k}**")
                if parts:
                    lines.append(f"{prefix}- " + "；".join(parts))
            else:
                lines.append(f"{prefix}- {str(item).strip()}")
        return lines

    if isinstance(val, dict):
        for k, v in val.items():
            if _is_empty(v):
                continue
            if isinstance(v, dict):
                hdr = "#" * min(6, level)
                lines.append(f"{hdr} {k}")
                lines.extend(_render_value(v, level=min(6, level + 1), indent=indent))
                lines.append("")
            elif isinstance(v, list):
                if all(isinstance(x, (str, int, float, bool)) for x in v) and sum(len(str(x)) for x in v) < 90:
                    joined = "、".join(str(x).strip() for x in v if not _is_empty(x))
                    lines.append(f"- **{k}**：{joined}")
                else:
                    lines.append(f"- **{k}**：")
                    lines.extend(_render_value(v, level=min(6, level + 1), indent=indent + 1))
            elif isinstance(v, str) and "\n" in v.strip():
                hdr = "#" * min(6, level)
                lines.append(f"{hdr} {k}")
                lines.append(_demote_headings(v.strip(), shift=max(0, level)))
                lines.append("")
            else:
                lines.append(f"- **{k}**：{str(v).strip()}")
        return lines

    return lines


def parse_stagedog_entry(entry_path: Path) -> tuple[dict[str, Any] | None, str]:
    raw = entry_path.read_text(encoding="utf-8").strip()
    m = _YAML_FENCE_RE.match(raw)
    if m:
        parsed = yaml.safe_load(m.group(1))
        if isinstance(parsed, dict):
            return parsed, raw
    return None, raw


def _is_isolated_scope_entity(data: dict[str, Any], scope_value: str) -> bool:
    if not scope_value:
        return False
    for id_key in ("机制标识", "角色标识", "事件标识", "关系标识", "地点标识"):
        block = data.get(id_key)
        if isinstance(block, dict) and block.get("作用域") == scope_value:
            return True
    return False


def _prune_compact_dict(domain: str, stem: str, data: dict[str, Any], compact_cfg: dict[str, Any]) -> dict[str, Any]:
    """Config-driven compact pruning from project.yaml export.compact."""
    if not compact_cfg:
        return data
    dom_rules = compact_cfg.get("domains") or {}
    rule = dom_rules.get(domain)
    if not isinstance(rule, dict):
        return data

    stem_overrides = rule.get("stem_overrides") or {}
    if isinstance(stem_overrides.get(stem), dict):
        sr = stem_overrides[stem]
        keep_top = sr.get("keep_top_keys")
        out = {k: data[k] for k in keep_top if k in data} if isinstance(keep_top, list) else dict(data)
    else:
        keep_top = rule.get("keep_top_keys")
        out = {k: data[k] for k in keep_top if k in data} if isinstance(keep_top, list) else dict(data)
        sub_keep = rule.get("keep_subkeys") or {}
        if isinstance(sub_keep, dict):
            for top_k, allowed_subs in sub_keep.items():
                if isinstance(out.get(top_k), dict) and isinstance(allowed_subs, list):
                    out[top_k] = {k: v for k, v in out[top_k].items() if k in allowed_subs}

    for drop_k in rule.get("drop_top_keys") or []:
        out.pop(drop_k, None)

    trims = (rule.get("trim_before_marker") or {}).get(stem) or {}
    if isinstance(trims, dict):
        for path_str, spec in trims.items():
            parts = path_str.split(".")
            cur: Any = out
            for part in parts[:-1]:
                if isinstance(cur, dict) and part in cur:
                    cur = cur[part]
                else:
                    cur = None
                    break
            leaf = parts[-1]
            if isinstance(cur, dict) and isinstance(cur.get(leaf), str) and isinstance(spec, dict):
                txt = cur[leaf]
                if spec.get("before") and spec["before"] in txt:
                    txt = txt.split(spec["before"], 1)[0].strip()
                if spec.get("from"):
                    idx = txt.find(spec["from"])
                    if idx != -1:
                        txt = txt[idx:].strip()
                cur[leaf] = txt
    return out


def _entry_sort_key(domain: str, item: dict[str, Any], orig_idx: int, compact_cfg: dict[str, Any] | None = None) -> tuple[int, int]:
    file_rel = str(item.get("文件", ""))
    priority_patterns = ((compact_cfg or {}).get("sort_priority") or {}).get(domain) or []
    for p_idx, pat in enumerate(priority_patterns):
        if str(pat) in file_rel:
            return (p_idx, orig_idx)
    if domain == "characters":
        return (0 if ("/protagonist." in file_rel or file_rel.endswith("protagonist.md")) else 1, orig_idx)
    return (len(priority_patterns), orig_idx)


def export_stagedog_bundle_to_md(
    bundle_dir: Path,
    *,
    title: str | None = None,
    domains: list[str] | None = None,
    profile: str = "full",
    isolation_cfg: dict[str, Any] | None = None,
    compact_cfg: dict[str, Any] | None = None,
) -> tuple[str, str | None, dict[str, int]]:
    """Read native StageDog index.yaml + entries/ and return (sfw_md, isolated_md, stats)."""
    index_path = bundle_dir / "index.yaml"
    if not index_path.is_file():
        raise FileNotFoundError(f"StageDog index.yaml not found: {index_path}")

    iso = isolation_cfg or {}
    scope_value = str(iso.get("scope_value", "nsfw_only"))
    isolated_keys = tuple(str(k) for k in (iso.get("nsfw_keys") or ()))
    cmp_cfg = compact_cfg or {}
    skip_domains = set(cmp_cfg.get("skip_domains") or ())
    skip_stems = set(cmp_cfg.get("skip_stems") or ())

    index_doc = yaml.safe_load(index_path.read_text(encoding="utf-8")) or {}
    groups_raw = index_doc.get("条目", [])
    domain_map: dict[str, list[dict[str, Any]]] = {}
    for grp in groups_raw:
        if isinstance(grp, dict) and grp.get("文件夹"):
            domain_map[str(grp["文件夹"])] = list(grp.get("条目") or [])

    ordered_domains: list[str] = []
    for d in DOMAIN_ORDER:
        if d in domain_map:
            ordered_domains.append(d)
    for d in domain_map:
        if d not in ordered_domains:
            ordered_domains.append(d)

    if profile == "compact-20k" and skip_domains:
        ordered_domains = [d for d in ordered_domains if d not in skip_domains]

    if domains:
        allowed = set(domains)
        ordered_domains = [d for d in ordered_domains if d in allowed]

    out: list[str] = []
    iso_mech_lines: list[str] = []
    iso_char_lines: list[str] = []
    if title:
        out.append(f"# {title}")
        out.append("")

    stats: dict[str, int] = {}
    for dom in ordered_domains:
        items = [it for it in domain_map.get(dom, []) if it.get("启用", True)]
        if not items:
            continue
        indexed = sorted(
            enumerate(items),
            key=lambda pair: _entry_sort_key(dom, pair[1], pair[0], cmp_cfg),
        )
        sec_title = DOMAIN_TITLES.get(dom, dom)
        section_lines: list[str] = []
        count = 0
        for _, item in indexed:
            rel_file = item.get("文件")
            if not rel_file:
                continue
            abs_file = bundle_dir / rel_file
            if not abs_file.is_file():
                continue
            if profile == "compact-20k" and abs_file.stem in skip_stems:
                continue
            entry_name = str(item.get("名称") or abs_file.stem)
            parsed, raw = parse_stagedog_entry(abs_file)
            if parsed is not None:
                if _is_isolated_scope_entity(parsed, scope_value):
                    iso_mech_lines.append(f"## {entry_name}")
                    iso_mech_lines.append("")
                    trimmed = {k: v for k, v in parsed.items() if k != "机制标识"}
                    iso_mech_lines.extend(_render_value(trimmed, level=3))
                    iso_mech_lines.append("")
                    stats["isolated_entities"] = stats.get("isolated_entities", 0) + 1
                    continue
                for iso_key in isolated_keys:
                    if dom == "characters" and iso_key in parsed and parsed[iso_key]:
                        mount_block = parsed.pop(iso_key)
                        iso_char_lines.append(f"## 角色隔离段：{entry_name} · {iso_key}")
                        iso_char_lines.append("")
                        iso_char_lines.extend(_render_value({iso_key: mount_block}, level=3))
                        iso_char_lines.append("")
                        stats["isolated_char_mounts"] = stats.get("isolated_char_mounts", 0) + 1

                section_lines.append(f"### {entry_name}")
                section_lines.append("")
                if profile == "compact-20k":
                    parsed = _prune_compact_dict(dom, abs_file.stem, parsed, cmp_cfg)
                section_lines.extend(_render_value(parsed, level=4))
            else:
                section_lines.append(f"### {entry_name}")
                section_lines.append("")
                section_lines.append(_demote_headings(raw, shift=3))
            section_lines.append("")
            count += 1
        if count > 0:
            out.append(f"## {sec_title}")
            out.append("")
            out.extend(section_lines)
            stats[dom] = count

    sfw_text = "\n".join(out)
    sfw_text = re.sub(r"\n{3,}", "\n\n", sfw_text).strip() + "\n"

    iso_combined = iso_mech_lines + iso_char_lines
    iso_text = None
    if iso_combined:
        iso_text = re.sub(r"\n{3,}", "\n\n", "\n".join(iso_combined)).strip() + "\n"

    return sfw_text, iso_text, stats


def splice_worldbook_and_preset(
    worldbook_md: str,
    preset_md: str,
    *,
    nsfw_appendix_md: str | None = None,
    appendix_heading: str = "# 【第二部分：独立非 SFW 扩展层（与 SFW 物理隔离）】",
) -> str:
    """Concatenate SFW worldbook -> optional isolated appendix -> preset."""
    parts = [worldbook_md.strip()]
    if nsfw_appendix_md and nsfw_appendix_md.strip():
        parts.extend([
            "",
            appendix_heading,
            "",
            nsfw_appendix_md.strip(),
        ])
        preset_hdr = "# 【第三部分：创作引擎与输出预设】"
    else:
        preset_hdr = "# 【第二部分：创作引擎与输出预设】"

    parts.extend([
        "",
        preset_hdr,
        "",
        preset_md.strip(),
        "",
    ])
    return "\n".join(parts)
