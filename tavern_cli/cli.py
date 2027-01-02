"""Main entrypoint for unified tavern-cli (StageDog overlay, dual-mode: single-card & multi-project workspace)."""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from .blueprint import sync_project_blueprint
from .export_md import export_stagedog_bundle_to_md, splice_worldbook_and_preset
from .skills import run_skills_command
from .merge import (
    check_schema_dict,
    dump_yaml,
    find_compound_keys,
    find_extra_keys,
    load_yaml,
    merge_values,
    sync_schema_dict,
)
from .sync import inspect_drive_changes, safe_drive_pull, save_sync_state, sync_all, sync_plan, sync_status
from .workspace import (
    WorkspaceConfig,
    inspect_node_status,
    load_workspace,
    run_doctor,
    validate_graph,
)

FRAMEWORK = Path(__file__).resolve().parent.parent
DEFAULT_SCHEMAS = FRAMEWORK / "schemas"
PROJECT_TEMPLATES = FRAMEWORK / "project_templates"
STANDARD_DOMAINS = ("characters", "locations", "events", "relations", "mechanics")

# SillyTavern native runtime macros always permitted in SSOT YAML
BUILTIN_RUNTIME_MACROS = {"user", "char"}

# SillyTavern runtime trigger keys forbidden in SSOT entity YAMLs
FORBIDDEN_ST_KEYS = {
    "sticky", "cooldown", "delay", "selectiveLogic", "scan_depth", "scanDepth",
    "probability", "insertion_order", "activation_strategy",
    "激活策略", "扫描深度", "激活概率", "插入位置", "蓝灯", "绿灯",
}
FORBIDDEN_ST_INLINE_RE = re.compile(
    r"(?i)\b(?:sticky|cooldown|selectiveLogic|scan_depth)\s*[:=]\s*\d+"
)

MACRO_RE = re.compile(r"\{\{([^{}]+)\}\}")
DUP_MACRO_RE = re.compile(r"(\{\{[^{}]+\}\})\s*\1")
BAD_LIST_CONCAT_RE = re.compile(r"(?:\n-\s|\s-\s[^A-Za-z0-9_])")

DEFAULT_ISOLATED_SCOPE = "nsfw_only"
DEFAULT_APPENDIX_HEADING = "# 【第二部分：独立非 SFW 扩展层（与 SFW 物理隔离）】"


def _ctx() -> tuple[WorkspaceConfig | None, Path, Path, Path, str]:
    """Return (workspace_cfg, root_dir, assets_root, derived_root, drive_remote)."""
    ws = load_workspace()
    if ws is not None:
        return ws, ws.root, ws.assets_root, ws.derived_root, ws.drive_remote
    root = Path(os.environ.get("TAVERN_WORKSPACE_ROOT", Path.cwd())).resolve()
    assets = Path(os.environ.get("TAVERN_ASSETS_ROOT", root / "assets"))
    derived = Path(os.environ.get("TAVERN_DERIVED_ROOT", root / "derived"))
    remote = os.environ.get("TAVERN_DRIVE_REMOTE", "")
    return None, root, assets, derived, remote


def _resolve_project(target: str) -> Path:
    ws = load_workspace()
    if ws is not None:
        return ws.resolve_target(target)
    return Path(target).resolve()


def _rel_label(path: Path, root: Path) -> str:
    try:
        return str(path.resolve().relative_to(root.resolve()))
    except ValueError:
        return path.name


def load_project_config(project_dir: Path) -> dict[str, Any]:
    return load_yaml(project_dir / "project.yaml") or {}


def load_isolation_config(project_dir: Path) -> dict[str, Any]:
    """Load config-driven SFW/NSFW isolation rules from project.yaml (zero hardcoded project terms)."""
    cfg = load_project_config(project_dir)
    raw = cfg.get("isolation") or {}
    if not isinstance(raw, dict):
        raw = {}
    scope_val = str(raw.get("scope_value") or DEFAULT_ISOLATED_SCOPE)
    nsfw_keys = {str(k) for k in (raw.get("nsfw_keys") or ())}
    leak_kws = [str(k) for k in (raw.get("leak_keywords") or ())]
    for k in sorted(nsfw_keys):
        if k and k not in leak_kws:
            leak_kws.append(k)
    if scope_val and scope_val not in leak_kws:
        leak_kws.append(scope_val)
    return {
        "scope_value": scope_val,
        "nsfw_keys": nsfw_keys,
        "leak_keywords": leak_kws,
        "appendix_heading": str(raw.get("appendix_heading") or DEFAULT_APPENDIX_HEADING),
    }


def load_compact_config(project_dir: Path) -> dict[str, Any]:
    cfg = load_project_config(project_dir)
    exp = cfg.get("export") or {}
    if isinstance(exp, dict) and isinstance(exp.get("compact"), dict):
        return exp["compact"]
    return {}


def parse_set_overrides(items: list[str] | None) -> dict[str, str]:
    overrides: dict[str, str] = {}
    for raw in items or []:
        if "=" not in raw:
            raise SystemExit(f"Invalid --set value '{raw}' (expected key=value)")
        k, v = raw.split("=", 1)
        overrides[k.strip()] = v.strip()
    return overrides


def load_placeholders(
    project_dir: Path,
    branch_cfg: dict[str, Any] | None = None,
    cli_overrides: dict[str, str] | None = None,
) -> tuple[dict[str, str], dict[str, list[str]]]:
    """Return (resolved_values, trigger_aliases_by_key) from project/branch/CLI."""
    cfg = load_project_config(project_dir)
    declared = cfg.get("placeholders") or {}
    values: dict[str, str] = {}
    aliases: dict[str, list[str]] = {}
    explicit_keys: set[str] = set()
    fallbacks: dict[str, str] = {}
    alias_targets: dict[str, str] = {}
    if isinstance(declared, dict):
        for key, spec in declared.items():
            ks = str(key)
            if isinstance(spec, dict):
                default_val = str(spec.get("default", "")).strip()
                explicit_val = str(spec.get("value", "")).strip() if spec.get("value") is not None else ""
                if explicit_val:
                    values[ks] = explicit_val
                    explicit_keys.add(ks)
                else:
                    values[ks] = default_val
                fb = str(spec.get("fallback", "")).strip()
                if fb:
                    fallbacks[ks] = fb
                ai = str(spec.get("alias_into", "")).strip()
                if ai:
                    alias_targets[ks] = ai
                als = [str(a).strip() for a in (spec.get("aliases") or []) if str(a).strip()]
                if default_val and default_val not in als:
                    als.append(default_val)
                aliases[ks] = als
            elif isinstance(spec, str):
                values[ks] = spec.strip()
                aliases[ks] = [spec.strip()] if spec.strip() else []

    if branch_cfg and isinstance(branch_cfg.get("placeholders"), dict):
        for k, v in branch_cfg["placeholders"].items():
            if v is not None and str(v).strip():
                ks = str(k)
                values[ks] = str(v).strip()
                explicit_keys.add(ks)

    for k, v in (cli_overrides or {}).items():
        if v:
            values[k] = v
            explicit_keys.add(k)

    for ks, fb in fallbacks.items():
        if ks not in explicit_keys and not values.get(ks):
            values[ks] = values.get(fb, fb)

    grouped_explicit: dict[str, list[str]] = {}
    for ks, target in alias_targets.items():
        if ks in explicit_keys and values.get(ks):
            tlist = aliases.setdefault(target, [])
            if values[ks] not in tlist:
                tlist.append(values[ks])
            grouped_explicit.setdefault(target, []).append(values[ks])
    for target, parts in grouped_explicit.items():
        if len(parts) >= 2:
            joined = "".join(parts)
            tlist = aliases.setdefault(target, [])
            if joined not in tlist:
                tlist.append(joined)

    return values, aliases


def render_placeholders(obj: Any, values: dict[str, str]) -> Any:
    """Substitute declared {{key}} placeholders while leaving {{user}} / {{char}} intact."""
    if not values:
        return obj
    if isinstance(obj, str):
        def _sub(match: re.Match[str]) -> str:
            name = match.group(1).strip()
            if name in BUILTIN_RUNTIME_MACROS:
                return match.group(0)
            if name in values and values[name]:
                return values[name]
            return match.group(0)
        return MACRO_RE.sub(_sub, obj)
    if isinstance(obj, list):
        return [render_placeholders(x, values) for x in obj]
    if isinstance(obj, dict):
        return {k: render_placeholders(v, values) for k, v in obj.items()}
    return obj


def _referenced_placeholder_keys(obj: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(obj, str):
        for m in MACRO_RE.finditer(obj):
            name = m.group(1).strip()
            if name not in BUILTIN_RUNTIME_MACROS:
                found.add(name)
    elif isinstance(obj, list):
        for item in obj:
            found.update(_referenced_placeholder_keys(item))
    elif isinstance(obj, dict):
        for v in obj.values():
            found.update(_referenced_placeholder_keys(v))
    return found


def get_schema_for_domain(project_dir: Path, domain: str) -> dict[str, Any] | None:
    local_override = project_dir / "schemas" / f"{domain}.yaml"
    if local_override.is_file():
        return load_yaml(local_override)
    std = DEFAULT_SCHEMAS / f"{domain}.yaml"
    if std.is_file():
        return load_yaml(std)
    return None


def resolve_branch_stack(
    project_dir: Path,
    branch: str,
    stage: str | None = None,
    *,
    strict: bool = True,
    ws: WorkspaceConfig | None = None,
) -> list[tuple[Path, str]]:
    """Return ordered list of (root_dir, layer_relpath). Supports @<node_id>:<layer>, shared:, external_roots."""
    bfile = project_dir / "branches" / f"{branch}.yaml"
    if not bfile.is_file():
        raise SystemExit(f"Branch manifest not found: {bfile}")
    bcfg = load_yaml(bfile) or {}
    stack_specs = bcfg.get("stack", ["base"])
    resolved: list[tuple[Path, str]] = []
    ext_roots = bcfg.get("external_roots") or {}
    ws_eff = ws if ws is not None else load_workspace()
    for item in stack_specs:
        if isinstance(item, str):
            if item.startswith("@") and ":" in item:
                node_id, layer_key = item[1:].split(":", 1)
                if ws_eff is None or node_id not in ws_eff.nodes:
                    if not strict:
                        continue
                    raise SystemExit(f"Workspace node '@{node_id}' not found in workspace.yaml (referenced in {bfile})")
                ext_dir = ws_eff.nodes[node_id].project_dir(ws_eff.root)
                if not (ext_dir / "entities").is_dir():
                    if not strict:
                        continue
                    raise SystemExit(f"Workspace node '@{node_id}' ({ext_dir}) missing entities/ directory in {bfile}")
                resolved.append((ext_dir, layer_key))
            elif ":" in item:
                prefix, layer_key = item.split(":", 1)
                if prefix == "shared":
                    rel = bcfg.get("shared_root", "../_shared")
                elif prefix in ext_roots:
                    rel = ext_roots[prefix]
                else:
                    raise SystemExit(f"Unknown external root prefix '{prefix}' in {bfile}")
                ext_dir = (project_dir / rel).resolve()
                if not (ext_dir / "entities").is_dir():
                    if not strict:
                        continue
                    raise SystemExit(
                        f"External root '{prefix}' ({rel} -> {ext_dir}) missing entities/ directory in {bfile}"
                    )
                resolved.append((ext_dir, layer_key))
            else:
                resolved.append((project_dir, item))
    if stage:
        resolved.append((project_dir, f"stages/{stage}"))
        resolved.append((project_dir, f"branches/{branch}/stages/{stage}"))
    return resolved


_ENTITY_SUBDIRS = ("layers", "stages", "branches")


def _is_entity_dir(path: Path) -> bool:
    if (path / "base.yaml").is_file() or (path / "nsfw.yaml").is_file():
        return True
    return any((path / sub).is_dir() for sub in _ENTITY_SUBDIRS)


def _iter_entity_dirs(dom_dir: Path) -> list[tuple[str, Path]]:
    """Recursively discover entity leaf directories under entities/<domain>/."""
    found: list[tuple[str, Path]] = []

    def _walk(cur: Path) -> None:
        for child in sorted(cur.iterdir()):
            if not child.is_dir() or child.name in _ENTITY_SUBDIRS:
                continue
            if _is_entity_dir(child):
                found.append((child.relative_to(dom_dir).as_posix(), child))
                continue
            sub_dirs = [c for c in child.iterdir() if c.is_dir()]
            sub_yamls = [c for c in child.iterdir() if c.is_file() and c.suffix == ".yaml"]
            if sub_yamls or not sub_dirs:
                found.append((child.relative_to(dom_dir).as_posix(), child))
            else:
                _walk(child)

    if dom_dir.is_dir():
        _walk(dom_dir)
    return sorted(found, key=lambda x: x[0])


def collect_entities(roots: list[Path]) -> list[tuple[str, str]]:
    found: set[tuple[str, str]] = set()
    for root in roots:
        ent_root = root / "entities"
        if not ent_root.is_dir():
            continue
        for dom_dir in sorted(ent_root.iterdir()):
            if not dom_dir.is_dir():
                continue
            for eid, _ in _iter_entity_dirs(dom_dir):
                found.add((dom_dir.name, eid))
    return sorted(found)


def resolve_entity(
    project_dir: Path,
    domain: str,
    entity_id: str,
    branch: str,
    stage: str | None = None,
    *,
    track_prov: bool = False,
    strict: bool = True,
    ws: WorkspaceConfig | None = None,
) -> tuple[dict[str, Any] | None, dict[str, str]]:
    _, ws_root, _, _, _ = _ctx()
    stack = resolve_branch_stack(project_dir, branch, stage, strict=strict, ws=ws)
    prov: dict[str, str] = {}
    acc: Any = None
    for root_dir, layer_key in stack:
        ent_dir = root_dir / "entities" / domain / Path(entity_id)
        cand = ent_dir / f"{layer_key}.yaml"
        if not cand.is_file():
            continue
        data = load_yaml(cand)
        src_label = _rel_label(cand, ws_root)
        if acc is None:
            acc = merge_values({}, data, source=src_label, prov=prov if track_prov else None)
        else:
            acc = merge_values(acc, data, source=src_label, prov=prov if track_prov else None)
    return acc, prov


def cmd_workspace(args: argparse.Namespace) -> int:
    ws = load_workspace()
    if ws is None:
        print("[FAIL] No workspace.yaml found (set TAVERN_WORKSPACE_ROOT or run inside a multi-project workspace).", file=sys.stderr)
        return 1
    if args.action == "list":
        nodes = ws.filter_nodes(kind=args.kind, rating=args.rating)
        for n in nodes:
            deps = ",".join(n.depends_on) or "-"
            sub = f"/{n.project_subpath}" if n.project_subpath else ""
            print(f"{n.id}\t{n.kind}\t{n.rating}\tdrive={n.drive}\t{n.path}{sub}\tdeps={deps}")
        return 0
    if args.action == "status":
        print(f"Workspace: {ws.name} ({ws.root})")
        print(f"Tool root: {ws.tool_root}")
        print(f"{'ID':<14} {'KIND':<8} {'RATING':<6} {'GIT':<10} {'DIRTY':<6} {'DRIVE':<6} {'TOOL_REF':<38} REMOTE")
        for n in ws.filter_nodes(kind=args.kind, rating=args.rating):
            st = inspect_node_status(ws, n)
            git_col = st["branch"] if st["is_git"] else "(no git)"
            dirty_col = str(st["dirty"]) if st["is_git"] else "-"
            print(f"{st['id']:<14} {st['kind']:<8} {st['rating']:<6} {git_col:<10} {dirty_col:<6} {str(st['drive']):<6} {st['tool_ref']:<38} {st['remote']}")
        return 0
    if args.action == "graph":
        errs = validate_graph(ws)
        for n in ws.nodes.values():
            arrow = ", ".join(f"@{d}" for d in n.depends_on) or "(root)"
            print(f"  @{n.id} [{n.kind}/{n.rating}] -> {arrow}")
        if errs:
            for e in errs:
                print(f"[FAIL] {e}", file=sys.stderr)
            return 1
        print(f"[PASS] workspace graph valid ({len(ws.nodes)} nodes, 0 cycles, 0 SFW->NSFW edges)")
        return 0
    if args.action == "doctor":
        issues = run_doctor(ws)
        if issues:
            for i in issues:
                print(f"[FAIL] {i}", file=sys.stderr)
            print(f"[FAIL] workspace doctor found {len(issues)} issue(s)", file=sys.stderr)
            return 1
        print(f"[PASS] workspace doctor clean ({len(ws.nodes)} nodes, tool_root={ws.tool_root})")
        return 0
    return 1


def cmd_sync_schema(args: argparse.Namespace) -> int:
    pdir = _resolve_project(args.project)
    ent_root = pdir / "entities"
    if not ent_root.is_dir():
        print(f"No entities/ directory in {pdir}", file=sys.stderr)
        return 1
    domains = [args.domain] if args.domain else sorted(d.name for d in ent_root.iterdir() if d.is_dir())
    changed_files = 0
    for dom in domains:
        schema = get_schema_for_domain(pdir, dom)
        if not schema:
            continue
        dom_dir = ent_root / dom
        if not dom_dir.is_dir():
            continue
        for _, eid_dir in _iter_entity_dirs(dom_dir):
            base_file = eid_dir / "base.yaml"
            if not base_file.is_file():
                continue
            current = load_yaml(base_file) or {}
            merged, added = sync_schema_dict(schema, current)
            if added:
                changed_files += 1
                print(f"[SYNC] {base_file.relative_to(pdir)}: +{len(added)} keys ({', '.join(added[:6])})")
                if not args.dry_run:
                    base_file.write_text(dump_yaml(merged), encoding="utf-8", newline="\n")
    print(f"sync-schema complete: {changed_files} base.yaml updated (dry_run={args.dry_run})")
    return 0



def _discover_entity_dirs(dom_dir: Path) -> list[tuple[str, Path]]:
    found: list[tuple[str, Path]] = []
    if not dom_dir.is_dir():
        return found
    for base_f in sorted(dom_dir.rglob("base.yaml")):
        edir = base_f.parent
        eid = str(edir.relative_to(dom_dir)).replace("\\", "/")
        found.append((eid, edir))
    return found


def cmd_map(args: argparse.Namespace) -> int:
    """Dynamically print a compact full-stack overview of a project (zero dead files)."""
    pdir = _resolve_project(args.project)
    cfg = load_yaml(pdir / "project.yaml") or {}
    proj_name = cfg.get("name") or pdir.name
    print(f"# MAP: {proj_name} ({pdir})")
    if cfg.get("universe"):
        print(f"- universe: {cfg.get("universe")} | shared_root: {cfg.get("shared_root", "-")}")
    branches_dir = pdir / "branches"
    if branches_dir.is_dir():
        b_items = []
        for bf in sorted(branches_dir.glob("*.yaml")):
            bd = load_yaml(bf) or {}
            stk = bd.get("stack") or []
            b_items.append(f"{bf.stem}({" -> ".join(str(x) for x in stk)})")
        if b_items:
            print("- branches: " + "; ".join(b_items))
    ent_root = pdir / "entities"
    domains = cfg.get("domains") or ["characters", "locations", "events", "relations", "mechanics"]
    print("## Entities & Overlays")
    for dom in domains:
        pairs = _discover_entity_dirs(ent_root / dom)
        if not pairs:
            continue
        print(f"### {dom} ({len(pairs)})")
        for eid, edir in pairs:
            overlays = []
            for sub in ("layers", "stages", "branches"):
                sdir = edir / sub
                if sdir.is_dir():
                    stems = [p.stem for p in sorted(sdir.glob("*.yaml"))]
                    if stems:
                        overlays.append(f"{sub}=[{",".join(stems)}]")
            if (edir / "nsfw.yaml").exists():
                overlays.append("nsfw.yaml")
            ov_str = (" | " + " ".join(overlays)) if overlays else ""
            print(f"- {dom}/{eid}{ov_str}")
    ws_root = pdir
    for anc in pdir.parents:
        if (anc / "workspace.yaml").exists():
            ws_root = anc
            break
    rel_lb = None
    try:
        rel_lb = pdir.relative_to(ws_root / "Lorebooks")
    except ValueError:
        rel_lb = None
    if rel_lb is not None:
        print("## Linked Asset Workspaces")
        for atype in ("Characters", "Regex", "Scripts"):
            adir = ws_root / atype / rel_lb
            if adir.is_dir():
                afiles = [str(p.relative_to(ws_root)) for p in sorted(adir.rglob("*")) if p.is_file()]
                print(f"- {atype}: {len(afiles)} file(s) ({adir})")
    corpus_dir = Path("/mnt/S770M/Assets/sfw/corpus") / proj_name
    if corpus_dir.is_dir():
        cdirs = sorted(str(p.relative_to(corpus_dir)) for p in corpus_dir.rglob("*") if p.is_dir())
        print(f"## Linked Corpus ({corpus_dir})")
        for cd in cdirs[:20]:
            cnt = sum(1 for x in (corpus_dir / cd).iterdir() if x.is_file())
            if cnt:
                print(f"- {cd}/ ({cnt} files)")
    return 0


def cmd_inspect(args: argparse.Namespace) -> int:
    """Dynamically inspect all layers (base/layers/stages/branches/nsfw) of matching entity."""
    pdir = _resolve_project(args.project)
    ent_root = pdir / "entities"
    query = args.entity.strip().lower()
    matches: list[tuple[str, str, Path]] = []
    for dom_dir in sorted(ent_root.iterdir()) if ent_root.is_dir() else []:
        if not dom_dir.is_dir():
            continue
        for eid, edir in _discover_entity_dirs(dom_dir):
            full = f"{dom_dir.name}/{eid}".lower()
            if query == full or query == eid.lower() or query in full:
                matches.append((dom_dir.name, eid, edir))
    if not matches:
        print(f"No entity matching {args.entity!r} in {pdir}", file=sys.stderr)
        return 1
    if len(matches) > 1:
        exact = [m for m in matches if m[1].lower() == query or f"{m[0]}/{m[1]}".lower() == query]
        if len(exact) == 1:
            matches = exact
        else:
            print(f"Multiple entities match {args.entity!r}: " + ", ".join(f"{d}/{e}" for d, e, _ in matches), file=sys.stderr)
            return 1
    dom, eid, edir = matches[0]
    print(f"# INSPECT: {dom}/{eid} ({edir})")
    files_to_show = [edir / "base.yaml"]
    for sub in ("layers", "stages", "branches"):
        sdir = edir / sub
        if sdir.is_dir():
            files_to_show.extend(sorted(sdir.glob("*.yaml")))
    if (edir / "nsfw.yaml").exists():
        files_to_show.append(edir / "nsfw.yaml")
    for f in files_to_show:
        if not f.exists():
            continue
        rel = f.relative_to(edir)
        print(f"\n--- {rel} ---")
        print(f.read_text(encoding="utf-8").rstrip())
    return 0


def cmd_preview(args: argparse.Namespace) -> int:
    pdir = _resolve_project(args.project)
    if "/" not in args.entity:
        print("Entity must be <domain>/<entity_id>, e.g. characters/gotoh_hitori", file=sys.stderr)
        return 1
    domain, entity_id = args.entity.split("/", 1)
    data, prov = resolve_entity(pdir, domain, entity_id, args.branch, args.stage, track_prov=args.provenance)
    if data is None:
        print(f"Entity {args.entity} disabled or not found in branch={args.branch}")
        return 1
    if args.resolve or args.set:
        bcfg = load_yaml(pdir / "branches" / f"{args.branch}.yaml") or {}
        ph_vals, _ = load_placeholders(pdir, bcfg, parse_set_overrides(args.set))
        data = render_placeholders(data, ph_vals)
    print(dump_yaml(data))
    if args.provenance:
        print("# === PROVENANCE ===")
        for k, v in sorted(prov.items()):
            print(f"# {k} <- {v}")
    return 0


def extract_keywords(
    domain: str,
    entity_id: str,
    data: dict[str, Any],
    *,
    extra_keys: list[str] | None = None,
) -> tuple[str, list[str], bool]:
    """Derive default StageDog entry name, keywords, and constant flag from entity content."""
    id_block = None
    for k in ("角色标识", "地点标识", "事件标识", "关系标识", "机制标识"):
        if isinstance(data.get(k), dict):
            id_block = data[k]
            break
    name = entity_id
    keys: list[str] = []
    if id_block:
        name = id_block.get("全名") or id_block.get("名称") or entity_id
        for field in ("全名", "名称", "罗马音"):
            val = id_block.get(field)
            if isinstance(val, str) and val.strip():
                keys.append(val.strip())
        aliases = id_block.get("别名")
        if isinstance(aliases, list):
            for a in aliases:
                if isinstance(a, str) and a.strip() and a.strip() not in keys:
                    keys.append(a.strip())
    for ek in extra_keys or []:
        if ek.strip() and ek.strip() not in keys:
            keys.append(ek.strip())
    if not keys:
        keys = [name]
    is_constant = domain == "mechanics" or (domain == "events" and id_block and id_block.get("详细度层级") == "macro")
    return name, keys, bool(is_constant)


def _build_single_project(
    pdir: Path,
    branch: str,
    stage: str | None = None,
    out_override: Path | None = None,
    cli_overrides: dict[str, str] | None = None,
    *,
    standalone: bool = False,
) -> tuple[str, Path, int]:
    ws, _, _, derived_root, _ = _ctx()
    cfg = load_project_config(pdir)
    work_name = cfg.get("name") or pdir.name
    bcfg = load_yaml(pdir / "branches" / f"{branch}.yaml") or {}
    ph_vals, ph_aliases = load_placeholders(pdir, bcfg, cli_overrides)

    out_dir = out_override.resolve() if out_override else (derived_root / work_name / "stagedog" / branch)
    entries_dir = out_dir / "entries"
    if entries_dir.is_dir():
        for old_md in entries_dir.rglob("*.md"):
            old_md.unlink()
    entries_dir.mkdir(parents=True, exist_ok=True)

    stack = resolve_branch_stack(pdir, branch, stage, strict=not standalone, ws=ws)
    roots = list(dict.fromkeys(r for r, _ in stack))
    entities = collect_entities(roots)

    grouped: dict[str, list[dict[str, Any]]] = {}
    order = 10
    built_count = 0
    for domain, eid in entities:
        raw_data, _ = resolve_entity(pdir, domain, eid, branch, stage, strict=not standalone, ws=ws)
        if not raw_data:
            continue
        id_keys_raw = _referenced_placeholder_keys(
            {k: raw_data.get(k) for k in ("角色标识", "地点标识", "事件标识", "关系标识", "机制标识") if k in raw_data}
        )
        data = render_placeholders(raw_data, ph_vals)

        rel_entry = Path("entries") / domain / f"{eid}.md"
        abs_entry = out_dir / rel_entry
        abs_entry.parent.mkdir(parents=True, exist_ok=True)
        abs_entry.write_text("```yaml\n" + dump_yaml(data) + "```\n", encoding="utf-8", newline="\n")

        extra_kw: list[str] = []
        for pk in sorted(id_keys_raw):
            if pk in ph_vals and ph_vals[pk]:
                extra_kw.append(ph_vals[pk])
            extra_kw.extend(ph_aliases.get(pk, []))
        disp_name, keys, is_const = extract_keywords(domain, eid, data, extra_keys=extra_kw)
        strategy: dict[str, Any] = {"类型": "蓝灯"} if is_const else {"类型": "绿灯", "关键字": keys, "扫描深度": 2}
        folder_key = f"{domain}/{Path(eid).parent.as_posix()}" if "/" in eid else domain
        grouped.setdefault(folder_key, []).append({
            "名称": disp_name,
            "启用": True,
            "激活策略": strategy,
            "插入位置": {"类型": "指定深度", "角色": "系统", "深度": 4 if domain == "events" else 0, "顺序": order},
            "激活概率": 100,
            "文件": rel_entry.as_posix(),
        })
        order += 5
        built_count += 1

    index_doc = {"条目": [{"文件夹": dom, "条目": items} for dom, items in grouped.items()]}
    header = "# yaml-language-server: $schema=https://testingcf.jsdelivr.net/gh/StageDog/tavern_sync/dist/schema/worldbook.zh.json\n"
    (out_dir / "index.yaml").write_text(header + dump_yaml(index_doc), encoding="utf-8", newline="\n")

    target_name = f"{work_name}-{branch}"
    sync_header = "# yaml-language-server: $schema=https://testingcf.jsdelivr.net/gh/StageDog/tavern_sync/dist/schema/settings.zh.json\n"
    sync_cfg = {
        "user名称": "<user>",
        "配置": {
            target_name: {
                "类型": "世界书",
                "酒馆中的名称": target_name,
                "本地文件路径": "index",
                "导出文件路径": f"export/{target_name}",
            }
        },
    }
    (out_dir / "tavern_sync.yaml").write_text(sync_header + dump_yaml(sync_cfg), encoding="utf-8", newline="\n")
    print(f"Built StageDog bundle ({built_count} entries) -> {out_dir}")
    return target_name, out_dir, built_count


def cmd_build(args: argparse.Namespace) -> int:
    pdir = _resolve_project(args.project)
    out = Path(args.out).resolve() if args.out else None
    _build_single_project(
        pdir,
        args.branch,
        args.stage,
        out,
        parse_set_overrides(args.set),
        standalone=bool(getattr(args, "standalone", False)),
    )
    return 0


def _run_tavern_sync_bundle(ts_path: Path, config_dir: Path, target_name: str) -> int:
    """Run upstream tavern_sync.mjs scoped to Derived config_dir (upstream resolves tavern_sync.yaml beside itself and has no --config flag)."""
    abs_dir = config_dir.resolve()
    staged_mjs = abs_dir / ".tavern_sync.mjs"
    shutil.copy2(ts_path, staged_mjs)
    try:
        return subprocess.run(["node", str(staged_mjs), "bundle", target_name], cwd=str(abs_dir)).returncode
    finally:
        if staged_mjs.exists():
            staged_mjs.unlink()


def _locate_tavern_sync(explicit: str | None) -> Path | None:
    if explicit:
        return Path(explicit).resolve()
    env_p = os.environ.get("TAVERN_SYNC_MJS")
    if env_p:
        return Path(env_p).resolve()
    cand = FRAMEWORK / "tavern_sync.mjs"
    return cand if cand.is_file() else None


def cmd_bundle(args: argparse.Namespace) -> int:
    ws, _, _, derived_root, _ = _ctx()
    ts_path = _locate_tavern_sync(args.tavern_sync)
    cli_overrides = parse_set_overrides(args.set)

    if args.all:
        if ws is None:
            print("[FAIL] --all bundle requires workspace.yaml", file=sys.stderr)
            return 1
        targets = ws.filter_nodes(kind=args.kind, rating=args.rating, require_project_dir=True)
        ws_sync_dir = derived_root / "_workspace"
        ws_sync_dir.mkdir(parents=True, exist_ok=True)
        agg_configs: dict[str, Any] = {}
        for n in targets:
            pdir = n.project_dir(ws.root)
            bfile = pdir / "branches" / f"{args.branch}.yaml"
            if not bfile.is_file():
                continue
            target_name, out_dir, _ = _build_single_project(pdir, args.branch, args.stage, None, cli_overrides)
            agg_configs[target_name] = {
                "类型": "世界书",
                "酒馆中的名称": target_name,
                "本地文件路径": (out_dir / "index").as_posix(),
                "导出文件路径": (out_dir / "export" / target_name).as_posix(),
            }
        sync_header = "# yaml-language-server: $schema=https://testingcf.jsdelivr.net/gh/StageDog/tavern_sync/dist/schema/settings.zh.json\n"
        (ws_sync_dir / "tavern_sync.yaml").write_text(
            sync_header + dump_yaml({"user名称": "<user>", "配置": agg_configs}),
            encoding="utf-8",
            newline="\n",
        )
        print(f"Aggregated {len(agg_configs)} config(s) -> {ws_sync_dir / 'tavern_sync.yaml'}")
        if not agg_configs:
            return 0
        if not ts_path or not ts_path.is_file():
            print("[INFO] tavern_sync.mjs not found; aggregated tavern_sync.yaml generated.", file=sys.stderr)
            return 0
        return _run_tavern_sync_bundle(ts_path, ws_sync_dir, "all")

    if not args.project:
        print("Provide <project> (or node id) or --all", file=sys.stderr)
        return 1
    pdir = _resolve_project(args.project)
    out = Path(args.out).resolve() if args.out else None
    target_name, out_dir, _ = _build_single_project(pdir, args.branch, args.stage, out, cli_overrides)
    if not ts_path or not ts_path.is_file():
        print(
            "[INFO] StageDog index.yaml & tavern_sync.yaml are ready. "
            "Set TAVERN_SYNC_MJS=/path/to/tavern_sync.mjs or pass --tavern-sync to bundle JSON/PNG.",
            file=sys.stderr,
        )
        return 0
    return _run_tavern_sync_bundle(ts_path, out_dir, target_name)


def cmd_export_md(args: argparse.Namespace) -> int:
    _, _, _, derived_root, _ = _ctx()
    iso_cfg: dict[str, Any] = {"scope_value": DEFAULT_ISOLATED_SCOPE, "nsfw_keys": set(), "leak_keywords": [DEFAULT_ISOLATED_SCOPE], "appendix_heading": DEFAULT_APPENDIX_HEADING}
    if args.worldbook_file:
        wb_path = Path(args.worldbook_file).resolve()
        if not wb_path.is_file():
            print(f"Worldbook file not found: {wb_path}", file=sys.stderr)
            return 1
        md_text = wb_path.read_text(encoding="utf-8")
        stats = {"worldbook_file": 1}
        default_out = wb_path.with_name(wb_path.stem + "-bundled.md")
        nsfw_text = None
    else:
        if not args.project:
            print("Either <project> or --worldbook-file is required", file=sys.stderr)
            return 1
        pdir = _resolve_project(args.project)
        cfg = load_project_config(pdir)
        iso_cfg = load_isolation_config(pdir)
        cmp_cfg = load_compact_config(pdir)
        work_name = cfg.get("name") or pdir.name
        bundle_dir = Path(args.bundle).resolve() if args.bundle else (derived_root / work_name / "stagedog" / args.branch)
        if args.rebuild or args.set or not (bundle_dir / "index.yaml").is_file():
            _build_single_project(pdir, args.branch, args.stage, bundle_dir, parse_set_overrides(args.set))
        domains = [d.strip() for d in args.domains.split(",") if d.strip()] if args.domains else None
        title = args.title if args.title is not None else f"{work_name}（{args.branch}）世界书设定总集"
        md_text, nsfw_text, stats = export_stagedog_bundle_to_md(
            bundle_dir,
            title=title,
            domains=domains,
            profile=args.profile,
            isolation_cfg={"scope_value": iso_cfg["scope_value"], "nsfw_keys": sorted(iso_cfg["nsfw_keys"])},
            compact_cfg=cmp_cfg,
        )
        default_out = bundle_dir / ("export-compact-20k.md" if args.profile == "compact-20k" else "export-readable.md")

    for leak_kw in iso_cfg["leak_keywords"]:
        if leak_kw and leak_kw in md_text:
            print(f"[FAIL] Export SFW isolation violated: found '{leak_kw}' in Part 1 SFW body", file=sys.stderr)
            return 1

    if args.preset:
        preset_path = Path(args.preset).resolve()
        if not preset_path.is_file():
            print(f"Preset file not found: {preset_path}", file=sys.stderr)
            return 1
        preset_text = preset_path.read_text(encoding="utf-8")
        md_text = splice_worldbook_and_preset(
            md_text,
            preset_text,
            nsfw_appendix_md=nsfw_text,
            appendix_heading=iso_cfg["appendix_heading"],
        )
    elif nsfw_text:
        md_text = md_text.strip() + f"\n\n{iso_cfg['appendix_heading']}\n\n" + nsfw_text.strip() + "\n"

    out_path = Path(args.out).resolve() if args.out else default_out
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(md_text, encoding="utf-8", newline="\n")
    summary = ", ".join(f"{k}={v}" for k, v in stats.items())
    print(f"Exported readable Markdown ({len(md_text)} chars; {summary}) -> {out_path}")
    return 0


def render_entities_and_branches_doc(pdir: Path) -> str:
    cfg = load_project_config(pdir)
    name = cfg.get("name") or pdir.name
    lines = [
        f"# {name} 实体与分支总表（自动生成）",
        "",
        "> 本文件由 `tavern-cli docs-gen` 直接从 `project.yaml`、`entities/`、`branches/` 自动生成，请勿手改。",
        "",
    ]
    placeholders = cfg.get("placeholders") or {}
    if isinstance(placeholders, dict) and placeholders:
        lines.extend([
            "## 可配置名字占位符",
            "",
            "| 占位符 | 默认值 | 默认触发别名 |",
            "| :--- | :--- | :--- |",
        ])
        for pk, spec in placeholders.items():
            if isinstance(spec, dict):
                dv = spec.get("default", "")
                als = "、".join(str(a) for a in (spec.get("aliases") or []))
            else:
                dv, als = str(spec), ""
            lines.append(f"| `{{{{{pk}}}}}` | {dv} | {als} |")
        lines.append("")

    ent_root = pdir / "entities"
    lines.extend(["## 实体矩阵清单", "", "| 域 | 实体 ID | `base.yaml` | `layers/` | `stages/` | `branches/` |", "| :--- | :--- | :---: | :--- | :--- | :--- |"])
    if ent_root.is_dir():
        for dom_dir in sorted(d for d in ent_root.iterdir() if d.is_dir()):
            for eid, eid_dir in _iter_entity_dirs(dom_dir):
                has_base = "有" if (eid_dir / "base.yaml").is_file() else "无"
                layers = ", ".join(sorted(p.stem for p in (eid_dir / "layers").glob("*.yaml"))) if (eid_dir / "layers").is_dir() else "-"
                stages = ", ".join(sorted(p.stem for p in (eid_dir / "stages").glob("*.yaml"))) if (eid_dir / "stages").is_dir() else "-"
                branches = ", ".join(sorted(p.stem for p in (eid_dir / "branches").glob("*.yaml"))) if (eid_dir / "branches").is_dir() else "-"
                lines.append(f"| `{dom_dir.name}` | `{eid}` | {has_base} | {layers or '-'} | {stages or '-'} | {branches or '-'} |")
    lines.append("")

    bdir = pdir / "branches"
    lines.extend(["## 分支叠层清单", "", "| 分支 | 说明 | `stack` 叠加顺序 |", "| :--- | :--- | :--- |"])
    if bdir.is_dir():
        for bf in sorted(bdir.glob("*.yaml")):
            bdata = load_yaml(bf) or {}
            desc = str(bdata.get("description", "")).replace("|", "\\|")
            stack_str = " → ".join(f"`{s}`" for s in (bdata.get("stack") or []))
            lines.append(f"| `{bf.stem}` | {desc} | {stack_str} |")
    lines.append("")
    return "\n".join(lines)


def cmd_docs_gen(args: argparse.Namespace) -> int:
    pdir = _resolve_project(args.project)
    out_path = Path(args.out).resolve() if args.out else (pdir / "docs" / "entities_and_branches.md")
    rendered = render_entities_and_branches_doc(pdir)
    if args.check:
        if not out_path.is_file() or out_path.read_text(encoding="utf-8") != rendered:
            print(f"[FAIL] Docs drift detected: {out_path} is out of date. Run `tavern-cli docs-gen {args.project}`.", file=sys.stderr)
            return 1
        print(f"[PASS] docs-gen --check: {out_path} is in sync")
        return 0
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(rendered, encoding="utf-8", newline="\n")
    print(f"Generated {out_path}")
    return 0


def _scan_forbidden_st_params(obj: Any, path_prefix: str = "") -> list[str]:
    hits: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            ks = str(k)
            full = f"{path_prefix}.{ks}" if path_prefix else ks
            if ks in FORBIDDEN_ST_KEYS:
                hits.append(f"forbidden SillyTavern key '{full}'")
            hits.extend(_scan_forbidden_st_params(v, full))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            hits.extend(_scan_forbidden_st_params(item, f"{path_prefix}[{idx}]"))
    elif isinstance(obj, str):
        m = FORBIDDEN_ST_INLINE_RE.search(obj)
        if m:
            hits.append(f"forbidden SillyTavern runtime param '{m.group(0)}' at {path_prefix}")
    return hits


def _scan_macros_and_hygiene(
    obj: Any,
    allowed_macros: set[str],
    forbidden_names: list[str],
    path_prefix: str = "",
    *,
    in_list: bool = False,
) -> list[str]:
    hits: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            ks = str(k)
            full = f"{path_prefix}.{ks}" if path_prefix else ks
            for fn in forbidden_names:
                if fn and fn in ks:
                    hits.append(f"forbidden hardcoded name '{fn}' in key '{full}'")
            hits.extend(_scan_macros_and_hygiene(v, allowed_macros, forbidden_names, full, in_list=False))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            hits.extend(_scan_macros_and_hygiene(item, allowed_macros, forbidden_names, f"{path_prefix}[{idx}]", in_list=True))
    elif isinstance(obj, str):
        if DUP_MACRO_RE.search(obj):
            hits.append(f"duplicate macro at {path_prefix}")
        if obj.count("{{") != obj.count("}}"):
            hits.append(f"unbalanced '{{{{' / '}}}}' macro at {path_prefix}")
        for m in MACRO_RE.finditer(obj):
            name = m.group(1).strip()
            if name not in allowed_macros:
                hits.append(f"undeclared macro '{{{{{name}}}}}' at {path_prefix}")
        for fn in forbidden_names:
            if fn and fn in obj:
                hits.append(f"forbidden hardcoded name '{fn}' at {path_prefix}")
        if in_list and len(obj) < 80 and BAD_LIST_CONCAT_RE.search(obj):
            hits.append(f"suspicious YAML list item concatenation at {path_prefix}: {obj!r}")
    return hits


def _compile_forbidden_terms(cfg: dict[str, Any], rel_proj: str) -> tuple[list[tuple[str, re.Pattern[str] | None, str]], list[str]]:
    """Compile declarative forbidden_terms rules from project.yaml (fail-closed)."""
    errors: list[str] = []
    rules: list[tuple[str, re.Pattern[str] | None, str]] = []
    raw = cfg.get("forbidden_terms")
    if raw is None:
        return rules, errors
    if not isinstance(raw, list):
        return rules, [f"[{rel_proj}] project.yaml forbidden_terms must be a list"]
    for idx, entry in enumerate(raw):
        if isinstance(entry, str):
            tok = entry.strip()
            if tok:
                rules.append((tok, None, ""))
        elif isinstance(entry, dict):
            reason = str(entry.get("reason") or "")
            if "regex" in entry and entry["regex"]:
                pat_str = str(entry["regex"])
                try:
                    rules.append((pat_str, re.compile(pat_str), reason))
                except re.error as exc:
                    errors.append(f"[{rel_proj}] Invalid forbidden_terms[{idx}].regex '{pat_str}': {exc}")
            elif "pattern" in entry and str(entry["pattern"]).strip():
                rules.append((str(entry["pattern"]).strip(), None, reason))
            else:
                errors.append(f"[{rel_proj}] forbidden_terms[{idx}] must define non-empty 'pattern' or 'regex'")
        else:
            errors.append(f"[{rel_proj}] forbidden_terms[{idx}] must be a string or mapping")
    return rules, errors


def _scan_forbidden_terms(
    obj: Any,
    rules: list[tuple[str, re.Pattern[str] | None, str]],
    *,
    skip_keys: frozenset[str] = frozenset(),
    path_prefix: str = "",
) -> list[str]:
    if not rules:
        return []
    hits: list[str] = []

    def _check_text(text: str, loc: str) -> None:
        for label, rx, reason in rules:
            matched = rx.search(text) if rx is not None else (label in text)
            if matched:
                suffix = f" ({reason})" if reason else ""
                hits.append(f"forbidden term '{label}' at {loc}{suffix}")

    if isinstance(obj, dict):
        for k, v in obj.items():
            ks = str(k)
            full = f"{path_prefix}.{ks}" if path_prefix else ks
            if ks in skip_keys:
                continue
            _check_text(ks, f"key:{full}")
            hits.extend(_scan_forbidden_terms(v, rules, skip_keys=skip_keys, path_prefix=full))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            hits.extend(_scan_forbidden_terms(item, rules, skip_keys=skip_keys, path_prefix=f"{path_prefix}[{idx}]"))
    elif isinstance(obj, str):
        _check_text(obj, path_prefix or "<root>")
    return hits


def _collect_undeclared_peer_tokens(ws: WorkspaceConfig, cur_node: Any) -> list[tuple[str, str]]:
    """Dynamically derive sibling node names and work slot_labels without hardcoded blacklists."""
    tokens: list[tuple[str, str]] = []
    seen: set[str] = set()
    allowed_ids = {cur_node.id, *cur_node.depends_on}
    for other_id, other in ws.nodes.items():
        if other_id in allowed_ids:
            continue
        other_dir = other.project_dir(ws.root)
        other_cfg = load_project_config(other_dir) if (other_dir / "project.yaml").is_file() else {}
        other_name = str(other_cfg.get("name") or "").strip()
        if len(other_name) >= 3 and other_name not in seen:
            seen.add(other_name)
            tokens.append((other_name, f"node:{other_id}:name"))
        if other.kind == "work":
            labels = other_cfg.get("slot_labels") or {}
            if isinstance(labels, dict):
                for lbl in labels.values():
                    s = str(lbl).strip()
                    if not s or "{{" in s or len(s) < 2 or s in seen:
                        continue
                    seen.add(s)
                    tokens.append((s, f"node:{other_id}:slot_label"))
    return tokens


def _scan_peer_tokens(obj: Any, tokens: list[tuple[str, str]], path_prefix: str = "") -> list[str]:
    if not tokens:
        return []
    hits: list[str] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            ks = str(k)
            full = f"{path_prefix}.{ks}" if path_prefix else ks
            for tok, src in tokens:
                if tok in ks:
                    hits.append(f"undeclared peer reference '{tok}' ({src}) at key:{full}")
            hits.extend(_scan_peer_tokens(v, tokens, full))
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            hits.extend(_scan_peer_tokens(item, tokens, f"{path_prefix}[{idx}]"))
    elif isinstance(obj, str):
        for tok, src in tokens:
            if tok in obj:
                hits.append(f"undeclared peer reference '{tok}' ({src}) at {path_prefix or '<root>'}")
    return hits


def _is_isolated_entity(data: dict[str, Any], scope_value: str = DEFAULT_ISOLATED_SCOPE) -> bool:
    for id_key in ("机制标识", "角色标识", "事件标识", "关系标识", "地点标识"):
        blk = data.get(id_key)
        if isinstance(blk, dict) and blk.get("作用域") == scope_value:
            return True
    return False


def check_global_schemas() -> list[str]:
    errors: list[str] = []
    for sf in sorted(DEFAULT_SCHEMAS.glob("*.yaml")):
        data = load_yaml(sf)
        if not isinstance(data, dict):
            errors.append(f"[schemas/{sf.name}] Schema root must be a mapping")
            continue
        ck = find_compound_keys(data)
        if ck:
            errors.append(f"[schemas/{sf.name}] Compound keys with 与/和/及/或 forbidden: {ck}")
    return errors


def check_single_project(pdir: Path, ws: WorkspaceConfig | None = None, ws_root: Path | None = None, standalone: bool = False) -> tuple[list[str], dict[str, int]]:
    """Run full StageDog SSOT validation on a single project directory."""
    errors: list[str] = []
    stats = {"entities": 0, "yamls": 0, "branches": 0}
    root_ref = ws_root or (ws.root if ws else pdir.parent)
    rel_proj = _rel_label(pdir, root_ref)
    cfg = load_project_config(pdir)
    iso_cfg = load_isolation_config(pdir)
    scope_val = iso_cfg["scope_value"]
    nsfw_keys = iso_cfg["nsfw_keys"]
    declared_placeholders = cfg.get("placeholders") or {}
    allowed_macros = set(BUILTIN_RUNTIME_MACROS) | (set(declared_placeholders.keys()) if isinstance(declared_placeholders, dict) else set())
    forbidden_names = [str(x) for x in (cfg.get("forbidden_names") or []) if str(x).strip()]
    forbidden_term_rules, ft_errors = _compile_forbidden_terms(cfg, rel_proj)
    errors.extend(ft_errors)
    ws_node = None
    peer_tokens: list[tuple[str, str]] = []
    if ws is not None and not standalone:
        resolved_pdir = pdir.resolve()
        for cand_node in ws.nodes.values():
            if cand_node.project_dir(ws.root).resolve() == resolved_pdir:
                ws_node = cand_node
                break
        if ws_node is not None and not ws_node.depends_on and ws_node.kind in ("module", "shared") and ws_node.id != "gbu_shared":
            peer_tokens = _collect_undeclared_peer_tokens(ws, ws_node)
    strict_naming = cfg.get("naming_style") == "strict_underscore"
    parent_prefixes = {str(x) for x in (cfg.get("layer_parent_prefixes") or ["nsfw", "sfw", "au"])}
    stage_parent_re = re.compile(r"^(?:y[1-9]\d*|s[1-9]\d*|uni|ep\d+)-[a-z0-9_]+$")

    symlinks = [p for p in pdir.rglob("*") if p.is_symlink()]
    if symlinks:
        errors.append(f"[{rel_proj}] Symlinks found: {[str(s.relative_to(pdir)) for s in symlinks[:5]]}")

    orig = pdir / "originals"
    if orig.is_dir() and not standalone:
        writable = [p for p in orig.rglob("*") if p.is_file() and p.name != "README.md" and os.access(p, os.W_OK)]
        if writable:
            errors.append(f"[{rel_proj}] Writable files in originals/: {[str(w.relative_to(pdir)) for w in writable[:5]]}")

    entries_dir = pdir / "entries"
    if entries_dir.is_dir():
        stray_entries = [p for p in entries_dir.rglob("*") if p.is_file() and p.name != "README.md"]
        if stray_entries:
            errors.append(
                f"[{rel_proj}] Stray handwritten files in SSOT entries/ (must be YAML in entities/): "
                f"{[str(s.relative_to(pdir)) for s in stray_entries[:10]]}"
            )

    local_schemas = pdir / "schemas"
    if local_schemas.is_dir():
        for sf in sorted(local_schemas.glob("*.yaml")):
            sdata = load_yaml(sf)
            if isinstance(sdata, dict):
                ck = find_compound_keys(sdata)
                if ck:
                    errors.append(f"[{rel_proj}] schemas/{sf.name} compound keys forbidden (与/和/及/或): {ck}")

    ent_root = pdir / "entities"
    if ent_root.is_dir():
        non_yamls = [p for p in ent_root.rglob("*") if p.is_file() and p.suffix != ".yaml"]
        if non_yamls:
            errors.append(
                f"[{rel_proj}] Non-YAML files forbidden in entities/: "
                f"{[str(s.relative_to(pdir)) for s in non_yamls[:10]]}"
            )

        for dom_dir in sorted(ent_root.iterdir()):
            if not dom_dir.is_dir():
                continue
            dom = dom_dir.name
            schema = get_schema_for_domain(pdir, dom)
            if dom not in STANDARD_DOMAINS and schema is None:
                errors.append(f"[{rel_proj}] Unknown entity domain '{dom}' (no schema found)")
                continue

            for eid, eid_dir in _iter_entity_dirs(dom_dir):
                if strict_naming:
                    for seg in eid.split("/"):
                        if "-" in seg:
                            parent = seg.rsplit("-", 1)[0]
                            if not (eid_dir.parent / parent).is_dir():
                                errors.append(
                                    f"[{rel_proj}] Naming violation in entities/{dom}/{eid}: "
                                    f"'-' is reserved for parent-child (parent '{parent}' not found); use '_' for compound names"
                                )
                                break
                yaml_files = sorted(eid_dir.rglob("*.yaml"))
                if not yaml_files:
                    errors.append(f"[{rel_proj}] Empty entity directory (no .yaml): {eid_dir.relative_to(pdir)}")
                    continue

                for yf in yaml_files:
                    stats["yamls"] += 1
                    rel_y = str(yf.relative_to(pdir))
                    is_base = (yf == eid_dir / "base.yaml")
                    is_nsfw_file = ("nsfw" in yf.stem.lower())
                    try:
                        ydata = load_yaml(yf)
                    except Exception as exc:
                        errors.append(f"[{rel_proj}] Invalid YAML syntax in {rel_y}: {exc}")
                        continue
                    if not isinstance(ydata, dict):
                        errors.append(f"[{rel_proj}] YAML root must be a mapping in {rel_y}")
                        continue

                    if strict_naming and "-" in yf.stem and not is_base:
                        parent_dir_name = yf.parent.name
                        stem_parent = yf.stem.rsplit("-", 1)[0]
                        if parent_dir_name == "layers":
                            ok_hier = stem_parent in parent_prefixes or (yf.parent / f"{stem_parent}.yaml").is_file()
                        elif parent_dir_name == "stages":
                            ok_hier = bool(stage_parent_re.match(yf.stem)) or (yf.parent / f"{stem_parent}.yaml").is_file()
                        elif parent_dir_name == "branches":
                            ok_hier = (pdir / "branches" / f"{stem_parent}.yaml").is_file()
                        else:
                            ok_hier = False
                        if not ok_hier:
                            errors.append(
                                f"[{rel_proj}] Naming violation in {rel_y}: "
                                f"'-' is reserved for parent-child (use '_' for compound names)"
                            )

                    st_hits = _scan_forbidden_st_params(ydata)
                    if st_hits:
                        errors.append(f"[{rel_proj}] {rel_y}: {st_hits[:4]}")

                    ck = find_compound_keys(ydata)
                    if ck:
                        errors.append(f"[{rel_proj}] {rel_y}: compound keys with 与/和/及/或 forbidden: {ck[:6]}")

                    hyg = _scan_macros_and_hygiene(ydata, allowed_macros, forbidden_names)
                    if hyg:
                        errors.append(f"[{rel_proj}] {rel_y}: {hyg[:4]}")

                    ft_hits = _scan_forbidden_terms(ydata, forbidden_term_rules)
                    if ft_hits:
                        errors.append(f"[{rel_proj}] {rel_y}: {ft_hits[:6]}")

                    if peer_tokens:
                        pt_hits = _scan_peer_tokens(ydata, peer_tokens)
                        if pt_hits:
                            errors.append(f"[{rel_proj}] {rel_y}: {pt_hits[:6]}")

                    is_nsfw_layer = is_nsfw_file or _is_isolated_entity(ydata, scope_val)
                    if is_base:
                        stats["entities"] += 1
                        if schema:
                            missing = check_schema_dict(schema, ydata)
                            if missing:
                                errors.append(f"[{rel_proj}] {rel_y} missing schema keys: {missing[:6]}")
                            extras = find_extra_keys(schema, ydata)
                            if extras:
                                errors.append(f"[{rel_proj}] {rel_y} extra undeclared keys: {extras[:6]}")
                        if not _is_isolated_entity(ydata, scope_val):
                            leaked_keys = sorted(set(ydata.keys()) & nsfw_keys)
                            if leaked_keys:
                                errors.append(f"[{rel_proj}] SFW base {rel_y} contains isolated keys: {leaked_keys}")
                    else:
                        if not ydata:
                            errors.append(f"[{rel_proj}] Sparse layer {rel_y} is empty")
                        if not is_nsfw_layer:
                            leaked_keys = sorted(set(ydata.keys()) & nsfw_keys)
                            if leaked_keys:
                                errors.append(f"[{rel_proj}] Non-NSFW layer {rel_y} contains isolated keys: {leaked_keys}")

    bdir = pdir / "branches"
    if bdir.is_dir():
        branch_stems = {bf.stem for bf in bdir.glob("*.yaml")}
        for bf in sorted(bdir.glob("*.yaml")):
            stats["branches"] += 1
            branch_name = bf.stem
            if strict_naming and "-" in branch_name:
                parent_br = branch_name.rsplit("-", 1)[0]
                if parent_br not in branch_stems:
                    errors.append(
                        f"[{rel_proj}] Naming violation in branches/{bf.name}: "
                        f"'-' is reserved for parent-child (parent branch '{parent_br}.yaml' not found); use '_'"
                    )
            try:
                bdata = load_yaml(bf)
            except Exception as exc:
                errors.append(f"[{rel_proj}] Invalid branch YAML {bf.name}: {exc}")
                continue
            if not isinstance(bdata, dict) or not bdata.get("stack"):
                errors.append(f"[{rel_proj}] Invalid branch manifest (missing stack): {bf.name}")
                continue

            br_ft_hits = _scan_forbidden_terms(bdata, forbidden_term_rules)
            if br_ft_hits:
                errors.append(f"[{rel_proj}] branches/{bf.name}: {br_ft_hits[:6]}")
            stack_refs = [str(s) for s in (bdata.get("stack") or [])]
            has_oc_ref = any("@oc_" in s for s in stack_refs)
            if ws_node is not None and not ws_node.depends_on and ws_node.kind in ("module", "shared", "oc"):
                ext_refs = [s for s in stack_refs if (s.startswith("@") and ":" in s) or s.startswith("shared:")]
                if ext_refs or (bdata.get("external_roots") or {}):
                    errors.append(
                        f"[{rel_proj}] branches/{bf.name}: zero-dependency node must not declare cross-node refs ({ext_refs or list((bdata.get('external_roots') or {}).keys())})"
                    )
            if peer_tokens:
                br_pt_hits = _scan_peer_tokens(bdata, peer_tokens)
                if br_pt_hits:
                    errors.append(f"[{rel_proj}] branches/{bf.name}: {br_pt_hits[:6]}")
            if forbidden_names and not has_oc_ref:
                br_hyg = _scan_macros_and_hygiene(bdata, allowed_macros, forbidden_names)
                if br_hyg:
                    errors.append(f"[{rel_proj}] branches/{bf.name}: {br_hyg[:4]}")

            ext_roots = bdata.get("external_roots") or {}
            if not isinstance(ext_roots, dict):
                errors.append(f"[{rel_proj}] {bf.name}: external_roots must be a mapping")
                continue
            if not standalone:
                for prefix, rel in ext_roots.items():
                    ext_dir = (pdir / str(rel)).resolve()
                    if not (ext_dir / "entities").is_dir():
                        errors.append(
                            f"[{rel_proj}] {bf.name}: external_roots.{prefix} ('{rel}' -> {ext_dir}) missing entities/ dir"
                        )

            try:
                stack = resolve_branch_stack(pdir, branch_name, strict=not standalone, ws=ws)
            except SystemExit as exc:
                errors.append(f"[{rel_proj}] {bf.name}: {exc}")
                continue

            for root_dir, layer_key in stack:
                matches: list[Path] = []
                er = root_dir / "entities"
                if er.is_dir():
                    for dom_d in sorted(er.iterdir()):
                        if not dom_d.is_dir():
                            continue
                        for _, ed in _iter_entity_dirs(dom_d):
                            cand = ed / f"{layer_key}.yaml"
                            if cand.is_file():
                                matches.append(cand)
                if not matches:
                    errors.append(
                        f"[{rel_proj}] {bf.name}: stack layer '{layer_key}' under {root_dir} matched 0 YAML files"
                    )

            if "nsfw" not in branch_name.lower():
                roots = list(dict.fromkeys(r for r, _ in stack))
                for dom, eid in collect_entities(roots):
                    merged, _ = resolve_entity(pdir, dom, eid, branch_name, strict=not standalone, ws=ws)
                    if not merged:
                        continue
                    if _is_isolated_entity(merged, scope_val):
                        errors.append(f"[{rel_proj}] SFW branch '{branch_name}' leaked isolated ({scope_val}) entity {dom}/{eid}")
                    leaked = sorted(set(merged.keys()) & nsfw_keys)
                    if leaked:
                        errors.append(f"[{rel_proj}] SFW branch '{branch_name}' leaked isolated keys {leaked} in {dom}/{eid}")

    # Pure-LB Gate: projects inside Lorebooks/ must not contain non-LB src/regex or src/script
    if "Lorebooks" in pdir.parts:
        for bad_sub in ("src/regex", "src/script", "src/ui"):
            if (pdir / bad_sub).exists():
                errors.append(f"[{rel_proj}] Pure-LB violation: non-LB directory {bad_sub} must live in top-level Regex/Scripts/Characters mirror")

    # Collect runtime asset dirs (local src/ for legacy or mirrored Regex/Scripts/Characters for stereo layout)
    scan_dirs: list[Path] = []
    if (pdir / "src").is_dir():
        scan_dirs.append(pdir / "src")
    ws_root_chk = None
    for anc in pdir.parents:
        if (anc / "workspace.yaml").exists():
            ws_root_chk = anc
            break
    if ws_root_chk is not None and (ws_root_chk / "Lorebooks").is_dir():
        try:
            rel_mirror = pdir.relative_to(ws_root_chk / "Lorebooks")
            for atype in ("Characters", "Regex", "Scripts"):
                mdir = ws_root_chk / atype / rel_mirror
                if mdir.is_dir():
                    scan_dirs.append(mdir)
        except ValueError:
            pass

    if scan_dirs and (forbidden_term_rules or forbidden_names or peer_tokens):
        regex_skip_keys = frozenset({"findRegex", "scriptName"})
        for sroot in scan_dirs:
            for sf in sorted(sroot.rglob("*")):
                if not sf.is_file() or sf.suffix not in (".json", ".yaml", ".js", ".ts") or sf.name == "link.yaml":
                    continue
                rel_s = str(sf.relative_to(ws_root_chk)) if ws_root_chk else str(sf)
                raw_text = sf.read_text(encoding="utf-8")
                if forbidden_names:
                    low_text = raw_text.lower()
                    name_hits = [fn for fn in forbidden_names if fn.lower() in low_text]
                    if name_hits:
                        errors.append(f"[{rel_proj}] {rel_s}: forbidden_names hit {name_hits[:6]}")
                if peer_tokens:
                    pt_raw = [f"{tok} ({src})" for tok, src in peer_tokens if tok in raw_text]
                    if pt_raw:
                        errors.append(f"[{rel_proj}] {rel_s}: undeclared peer reference {pt_raw[:6]}")
                if sf.suffix in (".json", ".yaml") and forbidden_term_rules:
                    try:
                        sdata = json.loads(raw_text) if sf.suffix == ".json" else load_yaml(sf)
                    except Exception as exc:
                        errors.append(f"[{rel_proj}] Invalid data syntax in {rel_s}: {exc}")
                        continue
                    ft_hits = _scan_forbidden_terms(sdata, forbidden_term_rules, skip_keys=regex_skip_keys)
                    if ft_hits:
                        errors.append(f"[{rel_proj}] {rel_s}: {ft_hits[:6]}")

    return errors, stats


def discover_all_projects(ws: WorkspaceConfig | None, ws_root: Path, *, kind: str | None = None, rating: str | None = None) -> list[Path]:
    if ws is not None:
        return [n.project_dir(ws.root) for n in ws.filter_nodes(kind=kind, rating=rating, require_project_dir=True)]
    skip_names = {FRAMEWORK.name, "node_modules", "dist", "build", "examples", "project_templates", "__pycache__"}
    candidates: set[Path] = set()
    for marker in ("entities", "entries", "branches"):
        for p in ws_root.rglob(marker):
            if not p.is_dir():
                continue
            rel_parts = p.relative_to(ws_root).parts
            if any(part.startswith(".") or part in skip_names for part in rel_parts):
                continue
            if "entities" in rel_parts and p.name == "branches":
                continue
            candidates.add(p.parent)
    return sorted(candidates)


def cmd_check(args: argparse.Namespace) -> int:
    ws, ws_root, _, _, _ = _ctx()
    all_errors: list[str] = check_global_schemas()
    if args.all:
        if ws is not None:
            all_errors.extend(validate_graph(ws))
        targets = discover_all_projects(ws, ws_root, kind=args.kind, rating=args.rating)
    else:
        if not args.project:
            print("Provide <project> (or node id) or --all", file=sys.stderr)
            return 1
        targets = [_resolve_project(args.project)]

    tot_ent = tot_yaml = tot_br = 0
    for t in targets:
        errs, st = check_single_project(t, ws=ws, ws_root=ws_root, standalone=bool(getattr(args, "standalone", False)))
        all_errors.extend(errs)
        tot_ent += st["entities"]
        tot_yaml += st["yamls"]
        tot_br += st["branches"]

    if all_errors:
        for e in all_errors:
            print(f"[FAIL] {e}", file=sys.stderr)
        print(f"[FAIL] check failed with {len(all_errors)} error(s) across {len(targets)} project(s)", file=sys.stderr)
        return 1

    names = ", ".join(_rel_label(t, ws_root) for t in targets)
    print(
        f"[PASS] check ({len(targets)} project(s): {names}): "
        f"{tot_ent} entities, {tot_yaml} YAMLs, {tot_br} branches valid; "
        f"0 compound keys, 0 extra base keys, 0 forbidden names, 0 forbidden terms, 0 macro errors, "
        f"0 stray md/non-yaml, 0 ST runtime params, 0 SFW/NSFW leaks, 0 symlinks"
    )
    return 0


def build_drive_whitelist(out_file: Path) -> int:
    ws, ws_root, _, _, _ = _ctx()
    files: set[str] = set()
    if ws is not None:
        for top in ws.drive_top_files:
            if (ws.root / top).is_file():
                files.add(top)
        for d in ws.drive_extra_dirs:
            p = ws.root / d
            if p.is_dir():
                for f in p.rglob("*"):
                    if f.is_file() and "__pycache__" not in f.parts and not f.name.endswith(".pyc"):
                        files.add(f.relative_to(ws.root).as_posix())
        for n in ws.nodes.values():
            if not n.drive:
                continue
            rdir = n.repo_dir(ws.root)
            if (rdir / ".git").exists():
                out = subprocess.check_output(
                    ["git", "-C", str(rdir), "ls-files", "-co", "--exclude-standard"],
                    text=True,
                )
                for line in out.splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    parts = set(line.split("/"))
                    if parts & ws.drive_skip_dirs:
                        continue
                    if line.endswith(("opencode.jsonc", ".sqlite3", ".pyc")):
                        continue
                    if (rdir / line).is_file():
                        files.add(f"{n.path}/{line}")
            elif rdir.is_dir():
                for f in rdir.rglob("*"):
                    if f.is_file() and not (set(f.relative_to(rdir).parts) & ws.drive_skip_dirs) and not f.name.endswith(".pyc"):
                        files.add(f.relative_to(ws.root).as_posix())
    else:
        for top in ("AGENTS.md", "INDEX.md", "HANDOFF.md", "justfile"):
            if (ws_root / top).is_file():
                files.add(top)
        for d in ("presets", "reports", "shared", "schemas", "templates", "docs"):
            p = ws_root / d
            if p.is_dir():
                for f in p.rglob("*"):
                    if f.is_file() and "__pycache__" not in f.parts and not f.name.endswith(".pyc"):
                        files.add(f.relative_to(ws_root).as_posix())

    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text("\n".join(sorted(files)) + "\n", encoding="utf-8", newline="\n")
    print(f"Whitelist generated: {len(files)} files -> {out_file}")
    return len(files)


def _whitelist_path(ws: WorkspaceConfig | None, ws_root: Path) -> Path:
    if ws is not None:
        return ws.drive_whitelist_file
    safe_name = re.sub(r"[^A-Za-z0-9_.-]+", "_", ws_root.name) or "tavern"
    return Path(tempfile.gettempdir()) / f"{safe_name}-drive-files.txt"


def cmd_drive(args: argparse.Namespace) -> int:
    ws, ws_root, _, _, drive_remote = _ctx()
    wl = _whitelist_path(ws, ws_root)
    if args.action == "whitelist":
        build_drive_whitelist(wl)
        return 0
    if not drive_remote:
        print("[FAIL] Set drive.remote in workspace.yaml or TAVERN_DRIVE_REMOTE before drive sync.", file=sys.stderr)
        return 1
    if args.action == "diff":
        build_drive_whitelist(wl)
        return subprocess.run(
            ["rclone", "check", str(ws_root), drive_remote, "--files-from", str(wl), "--drive-skip-gdocs", "--fast-list", "--one-way"],
        ).returncode
    if args.action == "push":
        if not getattr(args, "skip_check", False):
            rc = cmd_check(argparse.Namespace(project=None, all=True, kind=None, rating=None))
            if rc != 0:
                print("[BLOCKED] drive-push aborted because `tavern-cli check --all` failed.", file=sys.stderr)
                return rc
        build_drive_whitelist(wl)
        if ws is not None:
            diff_info = inspect_drive_changes(ws, wl)
            if not diff_info["ok"]:
                print(f"[BLOCKED] Failed to inspect Drive metadata (fail-closed): {diff_info['error']}", file=sys.stderr)
                return 1
            if diff_info["drive_modified"] or diff_info["conflicts"]:
                print(
                    f"[BLOCKED] Drive-side changes/conflicts detected "
                    f"(drive_modified={len(diff_info['drive_modified'])}, conflicts={len(diff_info['conflicts'])}). "
                    f"Run `tavern-cli drive pull` to inspect safely in Derived/ staging.",
                    file=sys.stderr,
                )
                return 1
        rc = subprocess.run(
            ["rclone", "copy", str(ws_root), drive_remote, "--files-from", str(wl), "--drive-skip-gdocs", "--fast-list", "--transfers", "64", "--checkers", "64", "--drive-chunk-size", "64M", "--drive-upload-cutoff", "64M", "--buffer-size", "64M", "--stats-one-line", "-v"],
        ).returncode
        if rc == 0 and ws is not None:
            save_sync_state(ws, wl)
        return rc
    if args.action == "pull":
        if ws is None:
            print("[BLOCKED] drive pull requires workspace.yaml so edits stage under Derived/ instead of overwriting workspace.", file=sys.stderr)
            return 1
        build_drive_whitelist(wl)
        return safe_drive_pull(ws, wl)
    return 1


def cmd_sync(args: argparse.Namespace) -> int:
    ws = load_workspace()
    if ws is None:
        print("[FAIL] sync requires workspace.yaml", file=sys.stderr)
        return 1
    wl = _whitelist_path(ws, ws.root)
    build_drive_whitelist(wl)
    stale_prefixes = tuple(
        [*(n.path for n in ws.nodes.values() if n.drive), *ws.drive_extra_dirs]
    )
    if args.action == "status":
        return sync_status(ws, wl, fetch=not args.no_fetch)
    if args.action == "plan":
        return sync_plan(ws, wl, stale_prefixes)
    if args.action == "all":
        if not args.skip_check:
            rc = cmd_check(argparse.Namespace(project=None, all=True, kind=None, rating=None))
            if rc != 0:
                print("[BLOCKED] sync all aborted because `tavern-cli check --all` failed.", file=sys.stderr)
                return rc
        return sync_all(ws, wl, stale_prefixes, prune_stale=args.prune_stale)
    return 1


def _render_tmpl(text: str, mapping: dict[str, str]) -> str:
    out = text
    for k, v in mapping.items():
        out = out.replace(f"@@{k}@@", v)
    return out


def cmd_init_project(args: argparse.Namespace) -> int:
    """Scaffold or upgrade a thin sd-fork project instance (zero duplicated CLI/schemas/node_modules)."""
    if not PROJECT_TEMPLATES.is_dir():
        print(f"[FAIL] project_templates/ missing in {FRAMEWORK}", file=sys.stderr)
        return 1
    target = Path(args.target).resolve()
    target.mkdir(parents=True, exist_ok=True)
    name = args.name or target.name
    tool_ref = args.tool_ref or "jiozhaoyue/tavern_helper_template@main"
    repo_part, _, ref_part = tool_ref.partition("@")
    ref_part = ref_part or "main"
    nsfw_extra = ""
    if args.rating == "nsfw":
        nsfw_extra = "\nisolation:\n  scope_value: nsfw_only\n  nsfw_keys: []\n"
    mapping = {
        "NAME": name,
        "TOOL_REF": tool_ref,
        "TOOL_REPO": repo_part,
        "TOOL_GIT_REF": ref_part,
        "BRANCH": args.branch,
        "UNIVERSE_LINE": f"universe: {args.universe}\n" if args.universe else "",
        "SHARED_LINE": f"shared_root: {args.shared_root}\n" if args.shared_root else "",
        "NSFW_BLOCK": nsfw_extra,
    }

    template_map = [
        ("project.yaml.tmpl", "project.yaml"),
        ("ignore.tmpl", ".ignore"),
        ("ignore.tmpl", ".rgignore"),
        ("ignore.tmpl", ".fdignore"),
        ("gitignore.tmpl", ".gitignore"),
        ("originals_README.md", "originals/README.md"),
        ("docs_README.md", "docs/README.md"),
    ]
    if args.with_ci:
        template_map.extend([
            ("project_ci.yaml.tmpl", ".github/workflows/project_ci.yaml"),
            ("project.templatesyncignore", ".github/.templatesyncignore"),
        ])

    written = 0
    for src_name, dst_rel in template_map:
        src_p = PROJECT_TEMPLATES / src_name
        dst_p = target / dst_rel
        if dst_p.exists() and not args.force:
            continue
        dst_p.parent.mkdir(parents=True, exist_ok=True)
        dst_p.write_text(_render_tmpl(src_p.read_text(encoding="utf-8"), mapping), encoding="utf-8", newline="\n")
        written += 1

    for dom in STANDARD_DOMAINS:
        (target / "entities" / dom).mkdir(parents=True, exist_ok=True)
    (target / "branches").mkdir(parents=True, exist_ok=True)
    print(f"init-project complete: {target} (name={name}, tool_ref={tool_ref}, files_written={written})")
    return 0


def cmd_sync_blueprint(args: argparse.Namespace) -> int:
    ws, ws_root, _, _, _ = _ctx()
    if args.all:
        if ws is not None:
            cand_dirs = [n.project_dir(ws.root) for n in ws.filter_nodes(kind=args.kind, rating=args.rating, require_project_dir=False)]
        else:
            cand_dirs = discover_all_projects(ws, ws_root, kind=args.kind, rating=args.rating)
        targets = [p for p in cand_dirs if (load_project_config(p)).get("blueprint")]
    else:
        if not args.project:
            print("Provide <project> (or node id) or --all", file=sys.stderr)
            return 1
        targets = [_resolve_project(args.project)]

    total_actions = 0
    all_errors: list[str] = []
    for t in targets:
        actions, errs = sync_project_blueprint(t, get_schema_for_domain, PROJECT_TEMPLATES, check_only=args.check)
        total_actions += len(actions)
        all_errors.extend(errs)
        for a in actions:
            print(f"[BLUEPRINT] {_rel_label(t, ws_root)}: {a}")
    if all_errors:
        for e in all_errors:
            print(f"[FAIL] {e}", file=sys.stderr)
        print(f"[FAIL] sync-blueprint found {len(all_errors)} drift issue(s) across {len(targets)} project(s)", file=sys.stderr)
        return 1
    mode = "check" if args.check else "sync"
    print(f"[PASS] sync-blueprint {mode} ({len(targets)} project(s), {total_actions} change(s))")
    return 0


def cmd_skills(args: argparse.Namespace) -> int:
    _, ws_root, _, derived_root, _ = _ctx()
    return run_skills_command(args.action, ws_root, derived_root)




def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tavern-cli", description="Dual-mode StageDog-overlay CLI (single-card & multi-project workspace)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_ws = sub.add_parser("workspace", help="Inspect and verify multi-project workspace.yaml & dependency graph")
    p_ws.add_argument("action", choices=["list", "status", "graph", "doctor"])
    p_ws.add_argument("--kind", default=None)
    p_ws.add_argument("--rating", default=None)
    p_ws.set_defaults(func=cmd_workspace)

    p_sync = sub.add_parser("sync-schema", help="Non-destructively propagate missing schema fields to all base.yaml")
    p_sync.add_argument("project", help="Project directory or workspace node id")
    p_sync.add_argument("--domain", default=None)
    p_sync.add_argument("--dry-run", action="store_true")
    p_sync.set_defaults(func=cmd_sync_schema)

    p_prev = sub.add_parser("preview", help="Preview merged entity for a given branch & stage")
    p_prev.add_argument("project")
    p_prev.add_argument("entity", help="<domain>/<entity_id>")
    p_prev.add_argument("--branch", default="main")
    p_prev.add_argument("--stage", default=None)
    p_prev.add_argument("--provenance", action="store_true")
    p_prev.add_argument("--resolve", action="store_true")
    p_prev.add_argument("--set", action="append", default=[])
    p_prev.set_defaults(func=cmd_preview)

    p_build = sub.add_parser("build", help="Compile entity matrix into StageDog native bundle under Derived/")
    p_build.add_argument("project")
    p_build.add_argument("--branch", default="main")
    p_build.add_argument("--stage", default=None)
    p_build.add_argument("--out", default=None)
    p_build.add_argument("--set", action="append", default=[])
    p_build.add_argument("--standalone", action="store_true", help="Single-repo standalone CI mode (skip missing sibling external roots)")
    p_build.set_defaults(func=cmd_build)

    p_bun = sub.add_parser("bundle", help="Compile StageDog bundle(s) and invoke tavern_sync.mjs bundle")
    p_bun.add_argument("project", nargs="?", default=None)
    p_bun.add_argument("--all", action="store_true", help="Aggregate all workspace projects into one tavern_sync.yaml and run bundle all")
    p_bun.add_argument("--kind", default=None)
    p_bun.add_argument("--rating", default=None)
    p_bun.add_argument("--branch", default="main")
    p_bun.add_argument("--stage", default=None)
    p_bun.add_argument("--out", default=None)
    p_bun.add_argument("--tavern-sync", default=None)
    p_bun.add_argument("--set", action="append", default=[])
    p_bun.set_defaults(func=cmd_bundle)

    p_exp = sub.add_parser("export-md", help="Export human-readable Markdown from native StageDog bundle")
    p_exp.add_argument("project", nargs="?", default=None)
    p_exp.add_argument("--branch", default="main")
    p_exp.add_argument("--stage", default=None)
    p_exp.add_argument("--bundle", default=None)
    p_exp.add_argument("--rebuild", action="store_true")
    p_exp.add_argument("--domains", default=None)
    p_exp.add_argument("--title", default=None)
    p_exp.add_argument("--worldbook-file", default=None)
    p_exp.add_argument("--profile", choices=["full", "compact-20k"], default="full")
    p_exp.add_argument("--preset", default=None)
    p_exp.add_argument("--out", default=None)
    p_exp.add_argument("--set", action="append", default=[])
    p_exp.set_defaults(func=cmd_export_md)

    p_docs = sub.add_parser("docs-gen", help="Generate docs/entities_and_branches.md from YAML SSOT")
    p_docs.add_argument("project")
    p_docs.add_argument("--out", default=None)
    p_docs.add_argument("--check", action="store_true")
    p_docs.set_defaults(func=cmd_docs_gen)

    p_chk = sub.add_parser("check", help="Validate StageDog SSOT (atomic keys, strict schema, naming, macros, isolation, graph)")
    p_chk.add_argument("project", nargs="?", default=None)
    p_chk.add_argument("--all", action="store_true")
    p_chk.add_argument("--kind", default=None)
    p_chk.add_argument("--rating", default=None)
    p_chk.add_argument("--standalone", action="store_true", help="Single-repo standalone CI mode (skip missing sibling external roots and checkout originals write bits)")
    p_chk.set_defaults(func=cmd_check)

    p_drv = sub.add_parser("drive", help="Manual full-speed Drive whitelist sync (push runs check --all first)")
    p_drv.add_argument("action", choices=["whitelist", "diff", "push", "pull"])
    p_drv.add_argument("--skip-check", action="store_true")
    p_drv.set_defaults(func=cmd_drive)

    p_syn = sub.add_parser("sync", help="3-way sync coordinator: Local <-> GitHub <-> Google Drive")
    p_syn.add_argument("action", choices=["status", "plan", "all"])
    p_syn.add_argument("--no-fetch", action="store_true")
    p_syn.add_argument("--prune-stale", action="store_true", help="Quarantine stale Drive files to _trash/YYYY-MM-DD/")
    p_syn.add_argument("--skip-check", action="store_true")
    p_syn.set_defaults(func=cmd_sync)

    p_init = sub.add_parser("init-project", help="Scaffold a thin sd-fork project instance (zero tool duplication)")
    p_init.add_argument("target", help="Target project directory")
    p_init.add_argument("--name", default=None)
    p_init.add_argument("--universe", default=None)
    p_init.add_argument("--shared-root", default=None)
    p_init.add_argument("--rating", choices=["sfw", "nsfw"], default="sfw")
    p_init.add_argument("--branch", default="main")
    p_init.add_argument("--tool-ref", default="jiozhaoyue/tavern_helper_template@main")
    p_init.add_argument("--with-ci", action="store_true", help="Generate .github/workflows/project_ci.yaml calling reusable workflow")
    p_init.add_argument("--force", action="store_true")
    p_init.set_defaults(func=cmd_init_project)

    p_bp = sub.add_parser("sync-blueprint", help="Non-destructively sync or check projects against a shared universe blueprint.yaml")
    p_bp.add_argument("project", nargs="?", default=None)
    p_bp.add_argument("--all", action="store_true")
    p_bp.add_argument("--kind", default=None)
    p_bp.add_argument("--rating", default=None)
    p_bp.add_argument("--check", action="store_true")
    p_bp.set_defaults(func=cmd_sync_blueprint)

    p_map = sub.add_parser("map", help="Dynamically print a compact full-stack overview of a project (zero dead files)")
    p_map.add_argument("project", nargs="?", default=None, help="Project alias or path")
    p_map.set_defaults(func=cmd_map)

    p_ins = sub.add_parser("inspect", help="Dynamically inspect all layers of a matching entity across base/layers/stages/branches")
    p_ins.add_argument("project", help="Project alias or path")
    p_ins.add_argument("entity", help="Entity ID or domain/entity_id (e.g. e08 or events/canon/tv/s1/e08)")
    p_ins.set_defaults(func=cmd_inspect)

    p_sk = sub.add_parser("skills", help="Pull, distribute, and verify external skill sources across harnesses from workspace.yaml")
    p_sk.add_argument("action", choices=["update", "sync", "verify"])
    p_sk.set_defaults(func=cmd_skills)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
