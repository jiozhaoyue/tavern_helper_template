"""Dual-mode multi-project workspace registry, dependency graph, and zero-duplication verifier."""
from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .merge import load_yaml


@dataclass(frozen=True)
class WorkspaceNode:
    id: str
    path: str
    kind: str = "work"
    rating: str = "sfw"
    project_subpath: str = ""
    depends_on: tuple[str, ...] = ()
    git: bool = False
    remote: str = ""
    drive: bool = True
    extra: dict[str, Any] = field(default_factory=dict)

    def repo_dir(self, ws_root: Path) -> Path:
        return (ws_root / self.path).resolve()

    def project_dir(self, ws_root: Path) -> Path:
        base = self.repo_dir(ws_root)
        return (base / self.project_subpath).resolve() if self.project_subpath else base


@dataclass
class WorkspaceConfig:
    root: Path
    name: str
    tool_root: Path
    assets_root: Path
    derived_root: Path
    drive_remote: str
    drive_top_files: tuple[str, ...]
    drive_extra_dirs: tuple[str, ...]
    drive_skip_dirs: frozenset[str]
    drive_whitelist_file: Path
    nodes: dict[str, WorkspaceNode]
    skills_sources: tuple[dict[str, str], ...] = ()

    def resolve_target(self, target: str) -> Path:
        if target in self.nodes:
            return self.nodes[target].project_dir(self.root)
        return Path(target).resolve()

    def filter_nodes(
        self,
        *,
        kind: str | None = None,
        rating: str | None = None,
        require_project_dir: bool = False,
    ) -> list[WorkspaceNode]:
        out: list[WorkspaceNode] = []
        for n in self.nodes.values():
            if kind and n.kind != kind:
                continue
            if rating and n.rating != rating:
                continue
            pdir = n.project_dir(self.root)
            if require_project_dir and not any((pdir / m).is_dir() for m in ("entities", "entries", "branches")):
                continue
            out.append(n)
        return out


def discover_workspace_file(explicit_root: Path | None = None) -> Path | None:
    if explicit_root is not None:
        cand = explicit_root / "workspace.yaml"
        return cand if cand.is_file() else None
    env_root = os.environ.get("TAVERN_WORKSPACE_ROOT")
    if env_root:
        cand = Path(env_root).resolve() / "workspace.yaml"
        if cand.is_file():
            return cand
    cwd = Path.cwd().resolve()
    for d in (cwd, *cwd.parents):
        cand = d / "workspace.yaml"
        if cand.is_file():
            return cand
    return None


def load_workspace(explicit_root: Path | None = None) -> WorkspaceConfig | None:
    ws_file = discover_workspace_file(explicit_root)
    if ws_file is None:
        return None
    root = ws_file.parent.resolve()
    raw = load_yaml(ws_file) or {}
    if not isinstance(raw, dict):
        raise SystemExit(f"Invalid workspace manifest (expected mapping): {ws_file}")

    tool_rel = raw.get("tool_root") or "."
    tool_root = (root / str(tool_rel)).resolve()
    assets_val = os.environ.get("TAVERN_ASSETS_ROOT") or raw.get("assets_root") or str(root / "assets")
    derived_val = os.environ.get("TAVERN_DERIVED_ROOT") or raw.get("derived_root") or str(root / "derived")
    assets_path = Path(assets_val)
    derived_path = Path(derived_val)
    if not assets_path.is_absolute():
        assets_path = (root / assets_path).resolve()
    if not derived_path.is_absolute():
        derived_path = (root / derived_path).resolve()

    drv = raw.get("drive") or {}
    drive_remote = os.environ.get("TAVERN_DRIVE_REMOTE") or str(drv.get("remote") or "")
    drive_top_files = tuple(str(x) for x in (drv.get("top_files") or ("AGENTS.md", "INDEX.md", "HANDOFF.md", "justfile", "workspace.yaml")))
    drive_extra_dirs = tuple(str(x) for x in (drv.get("extra_dirs") or ()))
    default_skip = {".runtime", ".claude", ".agents", ".opencode", ".obsidian", ".history", "build", "dist", "node_modules", "__pycache__"}
    drive_skip_dirs = frozenset(str(x) for x in (drv.get("skip_dirs") or default_skip))
    wl_raw = drv.get("whitelist_file")
    if wl_raw:
        wl_path = Path(str(wl_raw))
        drive_whitelist_file = wl_path if wl_path.is_absolute() else (root / wl_path).resolve()
    else:
        drive_whitelist_file = derived_path / "_workspace" / "drive_whitelist.txt"

    nodes: dict[str, WorkspaceNode] = {}
    for item in raw.get("nodes") or []:
        if not isinstance(item, dict) or not item.get("id") or not item.get("path"):
            raise SystemExit(f"Invalid node entry in {ws_file}: {item!r}")
        nid = str(item["id"])
        if nid in nodes:
            raise SystemExit(f"Duplicate node id '{nid}' in {ws_file}")
        nodes[nid] = WorkspaceNode(
            id=nid,
            path=str(item["path"]),
            kind=str(item.get("kind") or "work"),
            rating=str(item.get("rating") or "sfw"),
            project_subpath=str(item.get("project_subpath") or ""),
            depends_on=tuple(str(d) for d in (item.get("depends_on") or [])),
            git=bool(item.get("git", False)),
            remote=str(item.get("remote") or ""),
            drive=bool(item.get("drive", True)),
        )

    skills_sources: list[dict[str, str]] = []
    for item in raw.get("skills_sources") or []:
        if isinstance(item, dict) and item.get("path"):
            skills_sources.append({
                "id": str(item.get("id") or item["path"]),
                "path": str(item["path"]),
                "remote": str(item.get("remote") or ""),
            })

    return WorkspaceConfig(
        root=root,
        name=str(raw.get("workspace") or root.name),
        tool_root=tool_root,
        assets_root=assets_path,
        derived_root=derived_path,
        drive_remote=drive_remote,
        drive_top_files=drive_top_files,
        drive_extra_dirs=drive_extra_dirs,
        drive_skip_dirs=drive_skip_dirs,
        drive_whitelist_file=drive_whitelist_file,
        nodes=nodes,
        skills_sources=tuple(skills_sources),
    )


def validate_graph(ws: WorkspaceConfig) -> list[str]:
    """Check dependency existence, acyclicity, and strict SFW -> NSFW isolation."""
    errors: list[str] = []
    for n in ws.nodes.values():
        pdir = n.project_dir(ws.root)
        if not pdir.is_dir():
            errors.append(f"[{n.id}] Missing project dir: {pdir}")
        for dep_id in n.depends_on:
            dep = ws.nodes.get(dep_id)
            if dep is None:
                errors.append(f"[{n.id}] Unknown dependency '{dep_id}' in workspace.yaml")
                continue
            if n.rating == "sfw" and dep.rating == "nsfw":
                errors.append(f"[{n.id}] SFW node must not depend on NSFW node '{dep_id}'")
            if n.kind == "shared" and dep.kind == "work":
                errors.append(f"[{n.id}] Lower shared layer must not depend on work node '{dep_id}'")

    state: dict[str, int] = {}

    def dfs(nid: str, trail: list[str]) -> None:
        st = state.get(nid, 0)
        if st == 2:
            return
        if st == 1:
            cyc = " -> ".join([*trail[trail.index(nid):], nid])
            errors.append(f"Dependency cycle detected: {cyc}")
            return
        state[nid] = 1
        node = ws.nodes.get(nid)
        if node:
            for dep in node.depends_on:
                if dep in ws.nodes:
                    dfs(dep, [*trail, nid])
        state[nid] = 2

    for nid in ws.nodes:
        dfs(nid, [])

    return errors


def inspect_node_status(ws: WorkspaceConfig, node: WorkspaceNode) -> dict[str, Any]:
    rdir = node.repo_dir(ws.root)
    pdir = node.project_dir(ws.root)
    pcfg = load_yaml(pdir / "project.yaml") or {}
    info: dict[str, Any] = {
        "id": node.id,
        "kind": node.kind,
        "rating": node.rating,
        "drive": node.drive,
        "exists": pdir.is_dir(),
        "tool_ref": str(pcfg.get("tool_ref") or "-"),
        "is_git": (rdir / ".git").exists(),
        "branch": "-",
        "dirty": 0,
        "remote": "-",
    }
    if info["is_git"]:
        br = subprocess.run(["git", "-C", str(rdir), "branch", "--show-current"], capture_output=True, text=True)
        info["branch"] = br.stdout.strip() or "detached"
        st = subprocess.run(["git", "-C", str(rdir), "status", "-s"], capture_output=True, text=True)
        info["dirty"] = len([ln for ln in st.stdout.splitlines() if ln.strip()])
        rm = subprocess.run(["git", "-C", str(rdir), "remote", "get-url", "origin"], capture_output=True, text=True)
        info["remote"] = rm.stdout.strip() if rm.returncode == 0 else "NONE"
    return info


def _is_under(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _norm_repo_url(url: str) -> str:
    s = str(url or "").strip().rstrip("/")
    if s.endswith(".git"):
        s = s[:-4]
    return s.lower()


def _load_maintained_repos_registry() -> dict[str, dict[str, str]] | None:
    """Load optional external [[maintained_repos]] registry (fail-open only when absent; fail-closed if corrupt)."""
    home = Path.home()
    host = os.uname().nodename if hasattr(os, "uname") else ""
    user = os.environ.get("USER") or home.name
    candidates = [
        Path(os.environ["AGENT_ACCESS_REGISTRY"]) if os.environ.get("AGENT_ACCESS_REGISTRY") else None,
        home / "Repo/OPS-repo/cross-ops-repo/hosts" / host / f"{user}.toml" if host else None,
    ]
    reg_file = next((c for c in candidates if c is not None and c.is_file()), None)
    if reg_file is None:
        return None
    raw_text = reg_file.read_text(encoding="utf-8").replace("\r", "")
    repos: dict[str, dict[str, str]] = {}
    for m in re.finditer(r"\[\[maintained_repos\]\]([\s\S]*?)(?=\n\[|\Z)", raw_text):
        body = m.group(1)
        pm = re.search(r'^\s*path\s*=\s*"([^"]+)"', body, re.M)
        rm = re.search(r'^\s*remote\s*=\s*"([^"]*)"', body, re.M)
        if pm:
            p = str(Path(os.path.expanduser(pm.group(1))).resolve())
            repos[p] = {"remote": rm.group(1) if rm else ""}
    return repos


def run_doctor(ws: WorkspaceConfig) -> list[str]:
    issues: list[str] = validate_graph(ws)
    if not ws.tool_root.is_dir():
        issues.append(f"tool_root missing: {ws.tool_root}")
    elif _is_under(ws.tool_root, ws.root):
        issues.append(f"tool_root must reside outside workspace root: {ws.tool_root}")

    registry = _load_maintained_repos_registry()
    if registry is not None:
        if not registry:
            issues.append("maintained_repos registry is empty (fail-closed)")
        else:
            tool_resolved = str(ws.tool_root.resolve())
            if tool_resolved not in registry:
                issues.append(f"tool_root not registered in [[maintained_repos]]: {tool_resolved}")
            elif (ws.tool_root / ".git").exists():
                rm = subprocess.run(["git", "-C", str(ws.tool_root), "remote", "get-url", "origin"], capture_output=True, text=True)
                actual = rm.stdout.strip() if rm.returncode == 0 else ""
                expected = registry[tool_resolved]["remote"]
                if expected and _norm_repo_url(actual) != _norm_repo_url(expected):
                    issues.append(f"tool_root origin mismatch vs registry: actual={actual!r} expected={expected!r}")

    for src in ws.skills_sources:
        raw_p = os.path.expandvars(os.path.expanduser(src["path"]))
        sp = Path(raw_p)
        sdir = sp.resolve() if sp.is_absolute() else (ws.root / sp).resolve()
        if not sdir.is_dir():
            issues.append(f"[skills:{src['id']}] missing source dir: {sdir}")
        elif _is_under(sdir, ws.root):
            issues.append(f"[skills:{src['id']}] skills source must reside outside workspace root: {sdir}")
        elif registry is not None and str(sdir) not in registry:
            issues.append(f"[skills:{src['id']}] source dir not registered in [[maintained_repos]]: {sdir}")

    # Enforce strict workspace top-level allowlist (blocks stray *-fork, _framework, or rogue clones)
    allowed_top: set[str] = {
        *ws.drive_top_files,
        *ws.drive_extra_dirs,
        ".agents", ".claude", ".opencode", ".ignore", ".rgignore", ".fdignore", ".gitignore", ".gitattributes",
    }
    declared_git_roots: set[Path] = set()
    for n in ws.nodes.values():
        rel_parts = Path(n.path).parts
        if rel_parts:
            allowed_top.add(rel_parts[0])
        if n.git:
            declared_git_roots.add(n.repo_dir(ws.root))

    for entry in sorted(ws.root.iterdir()):
        if entry.name not in allowed_top:
            issues.append(f"Unregistered top-level entry in workspace (not in workspace.yaml allowlist): {entry.name}")

    # Scan entire workspace tree for unregistered .git directories (not just inside ws.nodes)
    skip_scan = {".agents", ".claude", ".opencode", "node_modules", "__pycache__"}
    for dirpath, dirnames, filenames in os.walk(ws.root):
        dp = Path(dirpath).resolve()
        dirnames[:] = [d for d in dirnames if d not in skip_scan]
        if ".git" in dirnames or ".git" in filenames:
            if dp not in declared_git_roots:
                issues.append(f"Unregistered .git repository inside workspace: {dp.relative_to(ws.root)}")
            if ".git" in dirnames:
                dirnames.remove(".git")

    for n in ws.nodes.values():
        rdir = n.repo_dir(ws.root)
        pdir = n.project_dir(ws.root)
        if n.git and not (rdir / ".git").exists():
            issues.append(f"[{n.id}] Declared git=true but missing .git in {rdir}")
        if n.git and n.remote and (rdir / ".git").exists():
            rm = subprocess.run(["git", "-C", str(rdir), "remote", "get-url", "origin"], capture_output=True, text=True)
            actual = rm.stdout.strip() if rm.returncode == 0 else ""
            if actual != n.remote:
                issues.append(f"[{n.id}] origin mismatch: actual={actual!r} expected={n.remote!r}")
        if registry is not None and n.git and str(rdir) not in registry:
            issues.append(f"[{n.id}] git node not registered in [[maintained_repos]]: {rdir}")

        # Verify thin-instance contract: zero nested .git, explicit tool_ref, zero duplicated tool files
        if rdir.is_dir():
            nested_gits = [
                g for g in rdir.rglob(".git")
                if g.parent.resolve() != rdir
            ]
            if nested_gits:
                issues.append(f"[{n.id}] Nested .git detected (must stay flat): {[str(g.relative_to(ws.root)) for g in nested_gits[:3]]}")

        if pdir.is_dir():
            pfile = pdir / "project.yaml"
            if not pfile.is_file():
                issues.append(f"[{n.id}] Missing project.yaml in {pdir.relative_to(ws.root)}")
            else:
                pcfg = load_yaml(pfile) or {}
                if not pcfg.get("tool_ref"):
                    issues.append(f"[{n.id}] project.yaml missing tool_ref (thin-instance binding to sd fork)")

            for dup_name in ("tavern_cli", "schemas", "@types", "node_modules", "tavern_sync.mjs", "webpack.config.ts"):
                for base_chk in {rdir, pdir}:
                    cand = base_chk / dup_name
                    if cand.resolve().parent == ws.tool_root:
                        continue
                    if cand.exists() and (cand.is_file() or (cand.is_dir() and any(cand.iterdir()))):
                        issues.append(f"[{n.id}] Duplicate tool artifact outside tool_root: {cand.relative_to(ws.root)}")

    # Also catch any stray top-level duplicate CLI/schema folders outside tool_root
    for dup_name in ("tavern_cli", "schemas"):
        for cand in sorted(ws.root.glob(f"*/{dup_name}")):
            if cand.resolve().parent == ws.tool_root:
                continue
            if cand.is_dir() and any(cand.iterdir()):
                issues.append(f"Duplicate {dup_name}/ detected outside tool_root: {cand.relative_to(ws.root)}")
    return issues
