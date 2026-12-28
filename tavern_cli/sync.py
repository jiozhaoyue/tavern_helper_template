"""Deterministic 3-way sync coordinator: Local <-> GitHub <-> Google Drive (no bisync, no --tpslimit)."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from .workspace import WorkspaceConfig


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _state_file(ws: WorkspaceConfig) -> Path:
    return ws.derived_root / "_workspace" / "sync_state.json"


def _load_state(ws: WorkspaceConfig) -> dict[str, Any]:
    sf = _state_file(ws)
    if sf.is_file():
        return json.loads(sf.read_text(encoding="utf-8"))
    return {"synced_at": None, "git_heads": {}, "file_hashes": {}}


def _save_state(ws: WorkspaceConfig, whitelist_file: Path) -> Path:
    git_heads: dict[str, str] = {}
    for n in ws.nodes.values():
        rdir = n.repo_dir(ws.root)
        if (rdir / ".git").exists():
            res = subprocess.run(["git", "-C", str(rdir), "rev-parse", "HEAD"], capture_output=True, text=True)
            if res.returncode == 0:
                git_heads[n.id] = res.stdout.strip()
    file_hashes: dict[str, str] = {}
    for line in whitelist_file.read_text(encoding="utf-8").splitlines():
        rel = line.strip()
        if not rel:
            continue
        fp = ws.root / rel
        if fp.is_file():
            file_hashes[rel] = _sha256(fp)
    state = {
        "synced_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "workspace": ws.name,
        "git_heads": git_heads,
        "file_count": len(file_hashes),
        "file_hashes": file_hashes,
    }
    sf = _state_file(ws)
    sf.parent.mkdir(parents=True, exist_ok=True)
    sf.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return sf


def _git_divergence(rdir: Path, *, do_fetch: bool = False) -> dict[str, Any]:
    if not (rdir / ".git").exists():
        return {"is_git": False}
    if do_fetch:
        subprocess.run(["git", "-C", str(rdir), "fetch", "--quiet", "origin"], capture_output=True)
    br = subprocess.run(["git", "-C", str(rdir), "branch", "--show-current"], capture_output=True, text=True).stdout.strip() or "main"
    dirty = len([ln for ln in subprocess.run(["git", "-C", str(rdir), "status", "-s"], capture_output=True, text=True).stdout.splitlines() if ln.strip()])
    head = subprocess.run(["git", "-C", str(rdir), "rev-parse", "--short", "HEAD"], capture_output=True, text=True).stdout.strip()
    rm = subprocess.run(["git", "-C", str(rdir), "remote", "get-url", "origin"], capture_output=True, text=True)
    has_remote = rm.returncode == 0
    ahead = behind = 0
    has_upstream = False
    if has_remote:
        ref = subprocess.run(["git", "-C", str(rdir), "rev-parse", "--verify", f"origin/{br}"], capture_output=True)
        if ref.returncode == 0:
            has_upstream = True
            cnt = subprocess.run(
                ["git", "-C", str(rdir), "rev-list", "--left-right", "--count", f"HEAD...origin/{br}"],
                capture_output=True,
                text=True,
            ).stdout.strip().split()
            if len(cnt) == 2:
                ahead, behind = int(cnt[0]), int(cnt[1])
    return {
        "is_git": True,
        "branch": br,
        "head": head,
        "dirty": dirty,
        "has_remote": has_remote,
        "has_upstream": has_upstream,
        "ahead": ahead,
        "behind": behind,
    }


def _classify_git(st: dict[str, Any]) -> str:
    if not st["is_git"]:
        return "NO_GIT"
    if not st["has_remote"]:
        return "NO_REMOTE"
    if st["ahead"] > 0 and st["behind"] > 0:
        return "CONFLICT"
    if st["behind"] > 0:
        return "GITHUB_AHEAD"
    if st["ahead"] > 0:
        return "LOCAL_AHEAD"
    if st["dirty"] > 0:
        return "DIRTY_LOCAL"
    return "CLEAN"


def _list_drive_stale_files(ws: WorkspaceConfig, whitelist_file: Path, prefixes: tuple[str, ...]) -> list[str]:
    wl_set = {ln.strip() for ln in whitelist_file.read_text(encoding="utf-8").splitlines() if ln.strip()}
    pref_tuple = tuple(p.rstrip("/") + "/" for p in prefixes)
    res = subprocess.run(
        [
            "rclone", "lsf", "--files-only", "--recursive", "--fast-list",
            "--exclude", "_trash/**", "--exclude", "Releases/**",
            ws.drive_remote,
        ],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        return []
    stale: list[str] = []
    for ln in res.stdout.splitlines():
        rel = ln.strip()
        if not rel or not rel.startswith(pref_tuple):
            continue
        if rel not in wl_set:
            stale.append(rel)
    return sorted(stale)


def sync_status(ws: WorkspaceConfig, whitelist_file: Path, *, fetch: bool = True) -> int:
    prev = _load_state(ws)
    print(f"Workspace: {ws.name} | Last sync baseline: {prev.get('synced_at') or '(none)'} ({prev.get('file_count', 0)} files)")
    print(f"{'NODE':<14} {'BRANCH':<10} {'HEAD':<9} {'AHEAD/BEHIND':<13} {'DIRTY':<6} STATE")
    for n in ws.nodes.values():
        st = _git_divergence(n.repo_dir(ws.root), do_fetch=fetch)
        label = _classify_git(st)
        if st["is_git"]:
            ab = f"+{st['ahead']}/-{st['behind']}"
            print(f"{n.id:<14} {st['branch']:<10} {st['head']:<9} {ab:<13} {st['dirty']:<6} {label}")
        else:
            print(f"{n.id:<14} {'-':<10} {'-':<9} {'-':<13} {'-':<6} {label}")

    if ws.drive_remote:
        rc = subprocess.run(
            ["rclone", "check", str(ws.root), ws.drive_remote, "--files-from", str(whitelist_file), "--drive-skip-gdocs", "--fast-list", "--one-way"],
        ).returncode
        print(f"Drive mirror check ({ws.drive_remote}): {'PASS' if rc == 0 else 'DIFF'}")
    return 0


def sync_plan(ws: WorkspaceConfig, whitelist_file: Path, stale_prefixes: tuple[str, ...]) -> int:
    sync_status(ws, whitelist_file, fetch=True)
    if ws.drive_remote:
        stale = _list_drive_stale_files(ws, whitelist_file, stale_prefixes)
        print(f"Stale Drive files under {list(stale_prefixes)}: {len(stale)}")
        for s in stale[:30]:
            print(f"  [STALE] {s}")
        if len(stale) > 30:
            print(f"  ... ({len(stale) - 30} more)")
    return 0


def sync_all(
    ws: WorkspaceConfig,
    whitelist_file: Path,
    stale_prefixes: tuple[str, ...],
    *,
    prune_stale: bool = False,
) -> int:
    if not ws.drive_remote:
        print("[FAIL] drive.remote missing in workspace.yaml", file=sys.stderr)
        return 1

    # 1. Reconcile Git <-> GitHub safely (never force-push, never auto-commit dirty work)
    conflicts = 0
    for n in ws.nodes.values():
        rdir = n.repo_dir(ws.root)
        st = _git_divergence(rdir, do_fetch=True)
        if not st["is_git"] or not st["has_remote"]:
            continue
        if st["has_upstream"]:
            # Ensure local tracking ref is wired cleanly
            subprocess.run(["git", "-C", str(rdir), "branch", "--set-upstream-to", f"origin/{st['branch']}"], capture_output=True)
        state = _classify_git(st)
        if state == "CONFLICT":
            print(f"[CONFLICT] {n.id}: local +{st['ahead']} / remote -{st['behind']} (manual merge required)")
            conflicts += 1
        elif state == "GITHUB_AHEAD":
            if st["dirty"] == 0:
                rc = subprocess.run(["git", "-C", str(rdir), "pull", "--ff-only", "origin", st["branch"]]).returncode
                if rc != 0:
                    conflicts += 1
            else:
                print(f"[HOLD] {n.id}: GitHub ahead by {st['behind']}, skipped pull because working tree has {st['dirty']} dirty file(s)")
        elif state == "LOCAL_AHEAD":
            subprocess.run(["git", "-C", str(rdir), "push", "origin", st["branch"]], check=True)
            print(f"[PUSHED] {n.id} -> origin/{st['branch']}")
        elif state == "DIRTY_LOCAL":
            print(f"[DIRTY] {n.id}: {st['dirty']} uncommitted file(s) kept intact (not auto-committed)")
        else:
            print(f"[GIT OK] {n.id} ({st['branch']} @ {st['head']})")

    # 2. Full-speed Local -> Drive whitelist copy (preserves native Google Docs, zero --tpslimit)
    rc_copy = subprocess.run([
        "rclone", "copy", str(ws.root), ws.drive_remote,
        "--files-from", str(whitelist_file),
        "--drive-skip-gdocs", "--fast-list",
        "--transfers", "64", "--checkers", "64",
        "--drive-chunk-size", "64M", "--drive-upload-cutoff", "64M", "--buffer-size", "64M",
        "--stats-one-line", "-v",
    ]).returncode
    if rc_copy != 0:
        return rc_copy

    # 3. Safely quarantine stale Drive files (single high-concurrency rclone move -> _trash/YYYY-MM-DD/, zero blind delete)
    if prune_stale:
        day = dt.datetime.now().strftime("%Y-%m-%d")
        stale = _list_drive_stale_files(ws, whitelist_file, stale_prefixes)
        if stale:
            stale_list_file = ws.derived_root / "_workspace" / f"stale_drive_{day}.txt"
            stale_list_file.parent.mkdir(parents=True, exist_ok=True)
            stale_list_file.write_text("\n".join(stale) + "\n", encoding="utf-8", newline="\n")
            trash_dst = f"{ws.drive_remote}/_trash/{day}"
            subprocess.run(["rclone", "mkdir", trash_dst], check=True)
            rc_mv = subprocess.run([
                "rclone", "move", ws.drive_remote, trash_dst,
                "--files-from", str(stale_list_file),
                "--drive-skip-gdocs", "--drive-server-side-across-configs",
                "--transfers", "32", "--checkers", "32",
                "--stats-one-line", "-v",
            ]).returncode
            if rc_mv != 0:
                return rc_mv
            # Also prune now-empty stale directories safely under managed prefixes (leave roots intact)
            for pref in stale_prefixes:
                subprocess.run(["rclone", "rmdirs", "--leave-root", f"{ws.drive_remote}/{pref.strip('/')}"], check=False)
        print(f"[QUARANTINED] {len(stale)} stale Drive file(s) -> {ws.drive_remote}/_trash/{day}/")

    # 4. Final Drive verification & save common-ancestor baseline
    rc_chk = subprocess.run([
        "rclone", "check", str(ws.root), ws.drive_remote,
        "--files-from", str(whitelist_file),
        "--drive-skip-gdocs", "--fast-list", "--one-way",
    ]).returncode
    if rc_chk != 0:
        return rc_chk

    sf = _save_state(ws, whitelist_file)
    print(f"[SYNC BASELINE SAVED] {sf}")
    return 1 if conflicts else 0
