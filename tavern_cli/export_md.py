"""Human-readable Markdown exporter built directly on native StageDog bundles."""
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

_COMPACT_SKIP_STEMS: set[str] = set()
_COMPACT_SKIP_DOMAINS: set[str] = {"relations", "locations"}
_COMPACT_PROTAGONIST_KEEP_KEYS: tuple[str, ...] = (
    "角色标识",
    "心理底核",
    "日常相处",
    "阶段演进",
    "语言风格",
    "反OOC红线",
)
_COMPACT_CHAR_KEEP_KEYS: tuple[str, ...] = (
    "角色标识",
    "心理底核",
    "日常相处",
    "语言风格",
    "反OOC红线",
)
_COMPACT_EVENT_KEEP_KEYS: tuple[str, ...] = (
    "事件内容",
)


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


def _is_nsfw_only_entity(data: dict[str, Any]) -> bool:
    for id_key in ("机制标识", "角色标识", "事件标识", "关系标识", "地点标识"):
        block = data.get(id_key)
        if isinstance(block, dict) and block.get("作用域") == "nsfw_only":
            return True
    return False


def _prune_compact_dict(domain: str, stem: str, data: dict[str, Any]) -> dict[str, Any]:
    if domain == "characters":
        if stem == "protagonist":
            return {k: data[k] for k in _COMPACT_PROTAGONIST_KEEP_KEYS if k in data}
        out = {k: data[k] for k in _COMPACT_CHAR_KEEP_KEYS if k in data}
        if isinstance(out.get("角色标识"), dict):
            out["角色标识"] = {k: v for k, v in out["角色标识"].items() if k in ("定位", "外在锚点")}
        if isinstance(out.get("日常相处"), dict):
            out["日常相处"] = {k: v for k, v in out["日常相处"].items() if k in ("人前状态", "独处反差")}
        if isinstance(out.get("心理底核"), dict):
            out["心理底核"] = {k: v for k, v in out["心理底核"].items() if k in ("核心诉求", "隐性软肋")}
        if isinstance(out.get("语言风格"), dict):
            out["语言风格"] = {k: v for k, v in out["语言风格"].items() if k in ("说话节奏", "口癖")}
        if isinstance(out.get("反OOC红线"), dict):
            out["反OOC红线"] = {k: v for k, v in out["反OOC红线"].items() if k in ("禁区",)}
        return out

    if domain == "events":
        out = {k: data[k] for k in _COMPACT_EVENT_KEEP_KEYS if k in data}
        if isinstance(out.get("事件内容"), dict):
            if stem == "timeline":
                out["事件内容"] = {k: v for k, v in out["事件内容"].items() if k in ("现场细节", "事后状态变更")}
            else:
                out["事件内容"] = {k: v for k, v in out["事件内容"].items() if k in ("宏观摘要", "现场细节")}
        return out

    if domain == "mechanics":
        out = dict(data)
        out.pop("机制标识", None)
        if stem == "interaction" and isinstance(out.get("规则正文"), dict):
            core = str(out["规则正文"].get("核心原则", ""))
            marker = "【长线情感驱动与纯情边界】"
            if marker in core:
                core = core.split(marker, 1)[0].strip()
            out["规则正文"] = {"核心原则": core}
        elif stem == "addressing" and isinstance(out.get("规则正文"), dict):
            core = str(out["规则正文"].get("核心原则", ""))
            idx = core.find("## 四、高质量配角群")
            if idx != -1:
                core = core[idx:].strip()
            out["规则正文"] = {"核心原则": core}
        return out

    return data


def _entry_sort_key(domain: str, item: dict[str, Any], orig_idx: int) -> tuple[int, int]:
    file_rel = str(item.get("文件", ""))
    if domain == "characters":
        if "/protagonist." in file_rel or file_rel.endswith("protagonist.md"):
            return (0, orig_idx)
        return (1, orig_idx)
    if domain == "events":
        if "timeline" in file_rel:
            return (0, orig_idx)
        if "main" in file_rel:
            return (1, orig_idx)
        if "side" in file_rel:
            return (2, orig_idx)
        return (3, orig_idx)
    if domain == "mechanics":
        if "world" in file_rel:
            return (0, orig_idx)
        if "shared" in file_rel:
            return (1, orig_idx)
        if "addressing" in file_rel:
            return (2, orig_idx)
        return (3, orig_idx)
    return (1, orig_idx)


def export_stagedog_bundle_to_md(
    bundle_dir: Path,
    *,
    title: str | None = None,
    domains: list[str] | None = None,
    profile: str = "full",
) -> tuple[str, str | None, dict[str, int]]:
    """Read native StageDog index.yaml + entries/ and return (sfw_md, isolated_nsfw_md, stats)."""
    index_path = bundle_dir / "index.yaml"
    if not index_path.is_file():
        raise FileNotFoundError(f"StageDog index.yaml not found: {index_path}")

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

    if profile == "compact-20k":
        ordered_domains = [d for d in ordered_domains if d not in _COMPACT_SKIP_DOMAINS]

    if domains:
        allowed = set(domains)
        ordered_domains = [d for d in ordered_domains if d in allowed]

    out: list[str] = []
    nsfw_mechanics_lines: list[str] = []
    nsfw_char_lines: list[str] = []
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
            key=lambda pair: _entry_sort_key(dom, pair[1], pair[0]),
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
            if profile == "compact-20k" and abs_file.stem in _COMPACT_SKIP_STEMS:
                continue
            entry_name = str(item.get("名称") or abs_file.stem)
            parsed, raw = parse_stagedog_entry(abs_file)
            if parsed is not None:
                if _is_nsfw_only_entity(parsed):
                    nsfw_mechanics_lines.append(f"## {entry_name}")
                    nsfw_mechanics_lines.append("")
                    trimmed = {k: v for k, v in parsed.items() if k != "机制标识"}
                    nsfw_mechanics_lines.extend(_render_value(trimmed, level=3))
                    nsfw_mechanics_lines.append("")
                    stats["nsfw_isolated"] = stats.get("nsfw_isolated", 0) + 1
                    continue
                for nsfw_key in ("专项控制面挂载", "私下暗涌", "亲密图谱"):
                    if dom == "characters" and nsfw_key in parsed and parsed[nsfw_key]:
                        mount_block = parsed.pop(nsfw_key)
                        nsfw_char_lines.append(f"## 角色隔离段：{entry_name} · {nsfw_key}")
                        nsfw_char_lines.append("")
                        nsfw_char_lines.extend(_render_value({nsfw_key: mount_block}, level=3))
                        nsfw_char_lines.append("")
                        stats["nsfw_char_mounts"] = stats.get("nsfw_char_mounts", 0) + 1

                section_lines.append(f"### {entry_name}")
                section_lines.append("")
                if profile == "compact-20k":
                    parsed = _prune_compact_dict(dom, abs_file.stem, parsed)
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

    nsfw_combined = nsfw_mechanics_lines + nsfw_char_lines
    nsfw_text = None
    if nsfw_combined:
        nsfw_text = re.sub(r"\n{3,}", "\n\n", "\n".join(nsfw_combined)).strip() + "\n"

    return sfw_text, nsfw_text, stats


def splice_worldbook_and_preset(
    worldbook_md: str,
    preset_md: str,
    *,
    nsfw_appendix_md: str | None = None,
) -> str:
    """Concatenate SFW worldbook -> optional isolated NSFW section -> preset."""
    parts = [worldbook_md.strip()]
    if nsfw_appendix_md and nsfw_appendix_md.strip():
        parts.extend([
            "",
            "# 【第二部分：独立 NSFW 专项控制面与角色挂载（与 SFW 物理隔离）】",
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
