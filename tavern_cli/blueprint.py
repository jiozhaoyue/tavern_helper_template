"""Generic blueprint sync & drift-check engine for multi-project universes (zero hardcoded work names)."""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

from .merge import dump_yaml, load_yaml, sync_schema_dict


def _resolve_blueprint_path(project_dir: Path, bp_ref: str) -> Path:
    p = Path(bp_ref)
    return p.resolve() if p.is_absolute() else (project_dir / p).resolve()


def _mapped_slug(slot_map: dict[str, Any], domain: str, slot_key: str) -> str:
    dom_map = slot_map.get(domain) or {}
    if isinstance(dom_map, dict) and dom_map.get(slot_key):
        return str(dom_map[slot_key]).strip()
    return slot_key


def _slot_label(slot_labels: dict[str, Any], domain: str, slot_key: str, slug: str) -> str:
    full = f"{domain}.{slot_key}"
    if full in slot_labels and str(slot_labels[full]).strip():
        return str(slot_labels[full]).strip()
    return slug


def _minimal_sparse_stub(domain: str, label: str, stub_cfg: dict[str, Any] | None = None) -> dict[str, Any]:
    if isinstance(stub_cfg, dict) and stub_cfg:
        return deepcopy(stub_cfg)
    if domain == "characters":
        return {"角色标识": {"定位": f"{label}（待填写）" if label else "待填写"}}
    if domain == "locations":
        return {"地点标识": {"定位": f"{label}（待填写）" if label else "待填写"}}
    if domain == "events":
        return {"事件标识": {"名称": label or "待填写", "详细度层级": "arc"}}
    if domain == "relations":
        return {"关系标识": {"名称": label or "待填写"}}
    if domain == "mechanics":
        return {"机制标识": {"名称": label or "待填写"}}
    return {"说明": label or "待填写"}


def _seed_base_from_schema(schema: dict[str, Any], domain: str, slug: str, label: str) -> dict[str, Any]:
    data = deepcopy(schema)
    if domain == "characters" and isinstance(data.get("角色标识"), dict):
        data["角色标识"]["全名"] = label
        data["角色标识"]["罗马音"] = slug
        data["角色标识"]["定位"] = "待填写"
    elif domain == "locations" and isinstance(data.get("地点标识"), dict):
        data["地点标识"]["名称"] = label
        data["地点标识"]["定位"] = "待填写"
    elif domain == "events" and isinstance(data.get("事件标识"), dict):
        data["事件标识"]["名称"] = label
        data["事件标识"]["详细度层级"] = "arc"
    elif domain == "relations" and isinstance(data.get("关系标识"), dict):
        data["关系标识"]["名称"] = label
    elif domain == "mechanics" and isinstance(data.get("机制标识"), dict):
        data["机制标识"]["名称"] = label
        data["机制标识"]["作用域"] = "local"
    return data


def _render_tmpl(text: str, mapping: dict[str, str]) -> str:
    out = text
    for k, v in mapping.items():
        out = out.replace(f"@@{k}@@", v)
    return out


def sync_project_blueprint(
    project_dir: Path,
    get_schema_fn: Any,
    templates_dir: Path,
    *,
    check_only: bool = False,
) -> tuple[list[str], list[str]]:
    """Sync or check a project against its declared blueprint.yaml. Returns (actions, errors)."""
    actions: list[str] = []
    errors: list[str] = []

    pfile = project_dir / "project.yaml"
    pcfg = load_yaml(pfile) or {}
    bp_ref = pcfg.get("blueprint")
    if not bp_ref:
        errors.append(f"[{project_dir.name}] project.yaml has no 'blueprint' field")
        return actions, errors

    bp_path = _resolve_blueprint_path(project_dir, str(bp_ref))
    if not bp_path.is_file():
        errors.append(f"[{project_dir.name}] Blueprint file not found: {bp_path}")
        return actions, errors

    bp = load_yaml(bp_path) or {}
    slot_map = pcfg.get("slot_map") or {}
    slot_labels = pcfg.get("slot_labels") or {}
    skipped_slots = set(str(x) for x in (pcfg.get("skip_slots") or ()))

    # 1. Ensure standard thin-instance skeleton files & dirs
    name = str(pcfg.get("name") or project_dir.name)
    tool_ref = str(pcfg.get("tool_ref") or bp.get("tool_ref") or "jiozhaoyue/tavern_helper_template@main")
    repo_part, _, ref_part = tool_ref.partition("@")
    ref_part = ref_part or "main"
    mapping = {
        "NAME": name,
        "TOOL_REF": tool_ref,
        "TOOL_REPO": repo_part,
        "TOOL_GIT_REF": ref_part,
        "BRANCH": str(bp.get("default_branch") or "main"),
        "UNIVERSE_LINE": f"universe: {pcfg['universe']}\n" if pcfg.get("universe") else "",
        "SHARED_LINE": f"shared_root: {pcfg['shared_root']}\n" if pcfg.get("shared_root") else "",
        "NSFW_BLOCK": "",
    }

    for rel_dir in bp.get("scaffold_dirs") or []:
        dpath = project_dir / str(rel_dir)
        if not dpath.is_dir():
            if check_only:
                errors.append(f"[{name}] Missing blueprint dir: {rel_dir}")
            else:
                dpath.mkdir(parents=True, exist_ok=True)
                actions.append(f"mkdir {rel_dir}")

    tmpl_files = [
        ("ignore.tmpl", ".ignore"),
        ("ignore.tmpl", ".rgignore"),
        ("ignore.tmpl", ".fdignore"),
        ("gitignore.tmpl", ".gitignore"),
        ("originals_README.md", "originals/README.md"),
        ("docs_README.md", "docs/README.md"),
        ("project_ci.yaml.tmpl", ".github/workflows/project_ci.yaml"),
        ("project.templatesyncignore", ".github/.templatesyncignore"),
    ]
    if bp.get("sync_thin_files", True) and templates_dir.is_dir():
        for src_name, dst_rel in tmpl_files:
            dst_p = project_dir / dst_rel
            src_p = templates_dir / src_name
            if not src_p.is_file() or dst_p.exists():
                continue
            if check_only:
                errors.append(f"[{name}] Missing thin-instance file: {dst_rel}")
            else:
                dst_p.parent.mkdir(parents=True, exist_ok=True)
                dst_p.write_text(_render_tmpl(src_p.read_text(encoding="utf-8"), mapping), encoding="utf-8", newline="\n")
                actions.append(f"create {dst_rel}")

    # 2. Sync entities/ slots across all 5 domains
    domains_spec = bp.get("slots") or {}
    for dom, slots in domains_spec.items():
        if not isinstance(slots, list):
            continue
        schema = get_schema_fn(project_dir, str(dom))
        for spec in slots:
            if isinstance(spec, str):
                slot_key, spec_dict = spec, {}
            elif isinstance(spec, dict) and spec.get("slot"):
                slot_key, spec_dict = str(spec["slot"]), spec
            else:
                continue
            full_slot = f"{dom}.{slot_key}"
            if full_slot in skipped_slots:
                continue
            if spec_dict.get("optional") and slot_key not in (slot_map.get(dom) or {}):
                continue

            slug = _mapped_slug(slot_map, str(dom), slot_key)
            label = _slot_label(slot_labels, str(dom), slot_key, slug)
            ent_dir = project_dir / "entities" / str(dom) / slug
            if not ent_dir.is_dir():
                if check_only:
                    errors.append(f"[{name}] Missing slot dir entities/{dom}/{slug} (blueprint slot {full_slot})")
                    continue
                ent_dir.mkdir(parents=True, exist_ok=True)
                actions.append(f"mkdir entities/{dom}/{slug}")

            has_base = bool(spec_dict.get("has_base", True))
            if has_base:
                base_file = ent_dir / "base.yaml"
                if not base_file.is_file():
                    if check_only:
                        errors.append(f"[{name}] Missing entities/{dom}/{slug}/base.yaml")
                    else:
                        seeded = _seed_base_from_schema(schema or {}, str(dom), slug, label)
                        if isinstance(spec_dict.get("base_defaults"), dict):
                            for bk, bv in spec_dict["base_defaults"].items():
                                if isinstance(bv, dict) and isinstance(seeded.get(bk), dict):
                                    seeded[bk].update(deepcopy(bv))
                                else:
                                    seeded[bk] = deepcopy(bv)
                        base_file.write_text(dump_yaml(seeded), encoding="utf-8", newline="\n")
                        actions.append(f"create entities/{dom}/{slug}/base.yaml")
                elif schema:
                    cur = load_yaml(base_file) or {}
                    merged, added = sync_schema_dict(schema, cur)
                    if added:
                        if check_only:
                            errors.append(f"[{name}] Schema drift in entities/{dom}/{slug}/base.yaml: missing {added[:5]}")
                        else:
                            base_file.write_text(dump_yaml(merged), encoding="utf-8", newline="\n")
                            actions.append(f"sync-schema entities/{dom}/{slug}/base.yaml (+{len(added)})")

            # Sync sparse layers, stages, entity branches, and optional adjacent files (e.g. nsfw.yaml)
            sparse_targets: list[tuple[str, dict[str, Any] | None]] = []
            for ln in spec_dict.get("layers") or []:
                if isinstance(ln, str):
                    stub = (bp.get("layer_stubs") or {}).get(ln)
                    sparse_targets.append((f"layers/{ln}.yaml", stub))
                elif isinstance(ln, dict) and ln.get("name"):
                    sparse_targets.append((f"layers/{ln['name']}.yaml", ln.get("stub")))
            for st in spec_dict.get("stages") or []:
                sparse_targets.append((f"stages/{st}.yaml", {"事件标识": {"名称": f"{label} · {st}", "详细度层级": "detail"}}))
            for br in spec_dict.get("branches") or []:
                sparse_targets.append((f"branches/{br}.yaml", {"事件标识": {"名称": f"{label} · {br}", "详细度层级": "arc"}}))
            for extra_file in spec_dict.get("extra_files") or []:
                ef_name = str(extra_file)
                stub = (bp.get("extra_file_stubs") or {}).get(ef_name)
                sparse_targets.append((ef_name, stub))

            for rel_y, stub_cfg in sparse_targets:
                yf = ent_dir / rel_y
                if yf.is_file():
                    continue
                if check_only:
                    errors.append(f"[{name}] Missing slot file entities/{dom}/{slug}/{rel_y}")
                else:
                    yf.parent.mkdir(parents=True, exist_ok=True)
                    data = _minimal_sparse_stub(str(dom), label, stub_cfg)
                    yf.write_text(dump_yaml(data), encoding="utf-8", newline="\n")
                    actions.append(f"create entities/{dom}/{slug}/{rel_y}")

    # 3. Sync top-level branches/<branch>.yaml manifests
    bdir = project_dir / "branches"
    for bname, bspec in (bp.get("branches") or {}).items():
        bf = bdir / f"{bname}.yaml"
        if bf.is_file():
            continue
        if check_only:
            errors.append(f"[{name}] Missing branch manifest branches/{bname}.yaml")
        else:
            bdir.mkdir(parents=True, exist_ok=True)
            bf.write_text(dump_yaml(deepcopy(bspec)), encoding="utf-8", newline="\n")
            actions.append(f"create branches/{bname}.yaml")

    return actions, errors
