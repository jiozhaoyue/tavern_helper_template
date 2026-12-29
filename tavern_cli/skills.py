"""Unified skill-source mirror & multi-harness distributor driven by workspace.yaml."""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

from .merge import load_yaml


def _load_skills_sources(ws_root: Path) -> list[dict[str, Any]]:
    ws_file = ws_root / "workspace.yaml"
    if not ws_file.is_file():
        return []
    raw = load_yaml(ws_file) or {}
    srcs = raw.get("skills_sources") or []
    return [s for s in srcs if isinstance(s, dict) and s.get("path")]


def _upstream_skill_ids(repo_dir: Path) -> list[str]:
    sdir = repo_dir / "skills"
    if not sdir.is_dir():
        return []
    return sorted(p.parent.name for p in sdir.glob("*/SKILL.md"))


def _resolve_target_path(ws_root: Path, derived_root: Path, raw_target: str) -> Path:
    if raw_target.startswith("$DERIVED/"):
        return (derived_root / raw_target[len("$DERIVED/"):]).resolve()
    p = Path(os.path.expandvars(os.path.expanduser(raw_target)))
    return p.resolve() if p.is_absolute() else (ws_root / p).resolve()


def _install_codex_layout(repo_dir: Path, target_dir: Path, lang: str) -> int:
    script = repo_dir / "scripts" / "install-codex-skills.py"
    if not script.is_file():
        print(f"[FAIL] Missing installer script: {script}", file=sys.stderr)
        return 1
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["python3", str(script), "--target", str(target_dir), "--language", lang, "--apply", "--replace"]
    return subprocess.run(cmd, cwd=str(repo_dir)).returncode


def _verify_codex_layout(repo_dir: Path, target_dir: Path) -> tuple[bool, str]:
    script = repo_dir / "scripts" / "install-codex-skills.py"
    if not target_dir.is_dir():
        return False, f"missing dir {target_dir}"
    res = subprocess.run(
        ["python3", str(script), "--target", str(target_dir), "--verify"],
        cwd=str(repo_dir),
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        return False, (res.stderr or res.stdout).strip().splitlines()[-1] if (res.stderr or res.stdout).strip() else "verify failed"
    try:
        data = json.loads(res.stdout)
        return True, f"matched={data.get('matchedSkills')}/{data.get('expectedSkills')} lang={data.get('language')}"
    except Exception:
        return True, "verified"


def _build_antigravity_plugin(repo_dir: Path, target_dir: Path, derived_root: Path, lang: str) -> int:
    builder = repo_dir / "scripts" / "build-antigravity-plugin.mjs"
    if not builder.is_file():
        print(f"[FAIL] Missing builder script: {builder}", file=sys.stderr)
        return 1
    ts = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    stage_dir = derived_root / "_workspace" / "skills_stage" / f"agy-{lang}-{ts}"
    stage_dir.parent.mkdir(parents=True, exist_ok=True)
    rc = subprocess.run(
        ["node", str(builder), "--language", lang, "--output-dir", str(stage_dir)],
        cwd=str(repo_dir),
    ).returncode
    if rc != 0:
        return rc
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    if target_dir.exists():
        backup_dir = derived_root / "_workspace" / "skills_backups" / f"{target_dir.name}-{ts}"
        backup_dir.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(target_dir), str(backup_dir))
    shutil.move(str(stage_dir), str(target_dir))
    print(f"[AGY] Installed native plugin ({lang}) -> {target_dir}")
    return 0


def _verify_antigravity_plugin(repo_dir: Path, target_dir: Path) -> tuple[bool, str]:
    expected = _upstream_skill_ids(repo_dir)
    if not (target_dir / "plugin.json").is_file():
        return False, f"missing plugin.json in {target_dir}"
    installed = sorted(p.parent.name for p in (target_dir / "skills").glob("*/SKILL.md")) if (target_dir / "skills").is_dir() else []
    missing = sorted(set(expected) - set(installed))
    extra = sorted(set(installed) - set(expected))
    if missing or extra:
        return False, f"drift missing={missing} extra={extra}"
    has_rule = (target_dir / "rules" / "AGENTS.md").is_file()
    has_agent = (target_dir / "agents" / "tavernweave.md").is_file()
    return True, f"matched={len(installed)}/{len(expected)} rule={has_rule} agent={has_agent}"


def _build_dsh_bundle(repo_dir: Path, target_dir: Path) -> int:
    builder = repo_dir / "scripts" / "build-dsh-plugin.mjs"
    if not builder.is_file():
        print(f"[FAIL] Missing builder script: {builder}", file=sys.stderr)
        return 1
    if not os.access(repo_dir, os.W_OK):
        print(f"[FAIL] Source repo is read-only ({repo_dir}); cannot run in-place build-dsh-plugin.mjs. Stage a writable build copy under Derived/.", file=sys.stderr)
        return 1
    target_dir.mkdir(parents=True, exist_ok=True)
    rc = subprocess.run(["node", str(builder)], cwd=str(repo_dir)).returncode
    if rc != 0:
        return rc
    dist_dir = repo_dir / "dist"
    tgzs = sorted(dist_dir.rglob("*.tgz")) if dist_dir.is_dir() else []
    if not tgzs:
        print(f"[FAIL] No DSH .tgz produced under {dist_dir}", file=sys.stderr)
        return 1
    dst = target_dir / tgzs[-1].name
    shutil.copy2(tgzs[-1], dst)
    print(f"[DSH] Staged bundle -> {dst}")
    return 0


def _verify_dsh_bundle(repo_dir: Path, target_dir: Path) -> tuple[bool, str]:
    if not target_dir.is_dir():
        return False, f"missing dir {target_dir}"
    tgzs = sorted(target_dir.glob("*.tgz"))
    if not tgzs:
        return False, f"no .tgz in {target_dir}"
    return True, f"bundle={tgzs[-1].name}"


def run_skills_command(action: str, ws_root: Path, derived_root: Path) -> int:
    sources = _load_skills_sources(ws_root)
    if not sources:
        print("[FAIL] No skills_sources declared in workspace.yaml", file=sys.stderr)
        return 1

    overall_rc = 0
    for src in sources:
        sid = str(src.get("id") or src["path"])
        raw_src = Path(os.path.expandvars(os.path.expanduser(str(src["path"]))))
        repo_dir = raw_src.resolve() if raw_src.is_absolute() else (ws_root / raw_src).resolve()
        if not repo_dir.is_dir():
            print(f"[FAIL] [{sid}] source dir missing: {repo_dir}", file=sys.stderr)
            overall_rc = 1
            continue

        if action == "update":
            if (repo_dir / ".git").exists():
                rc = subprocess.run(["git", "-C", str(repo_dir), "pull", "--ff-only"]).returncode
                if rc != 0:
                    print(f"[FAIL] [{sid}] git pull --ff-only failed", file=sys.stderr)
                    overall_rc = 1
                    continue
            else:
                print(f"[WARN] [{sid}] not a git repo; skipping pull")

        lang = str(src.get("language") or "zh-CN")
        expected = _upstream_skill_ids(repo_dir)
        head = ""
        if (repo_dir / ".git").exists():
            head = subprocess.run(["git", "-C", str(repo_dir), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
        print(f"[SOURCE] {sid} @ {head or 'local'} ({len(expected)} skills, lang={lang})")

        for tgt in src.get("targets") or []:
            kind = str(tgt.get("kind") or "")
            raw_path = str(tgt.get("path") or "")
            if not kind or not raw_path:
                continue
            tpath = _resolve_target_path(ws_root, derived_root, raw_path)

            if action in ("sync", "update"):
                if kind in ("codex_skills", "claude_skills", "opencode_skills"):
                    rc = _install_codex_layout(repo_dir, tpath, lang)
                elif kind == "antigravity_plugin":
                    rc = _build_antigravity_plugin(repo_dir, tpath, derived_root, lang)
                elif kind == "dsh_bundle":
                    rc = _build_dsh_bundle(repo_dir, tpath)
                else:
                    print(f"[FAIL] Unknown target kind '{kind}'", file=sys.stderr)
                    rc = 1
                if rc != 0:
                    overall_rc = rc
                    continue

            if action in ("verify", "sync", "update"):
                if kind in ("codex_skills", "claude_skills", "opencode_skills"):
                    ok, msg = _verify_codex_layout(repo_dir, tpath)
                elif kind == "antigravity_plugin":
                    ok, msg = _verify_antigravity_plugin(repo_dir, tpath)
                elif kind == "dsh_bundle":
                    ok, msg = _verify_dsh_bundle(repo_dir, tpath)
                else:
                    ok, msg = False, f"unknown kind '{kind}'"
                status = "PASS" if ok else "FAIL"
                print(f"  [{status}] {kind} -> {tpath} ({msg})")
                if not ok:
                    overall_rc = 1
    return overall_rc
