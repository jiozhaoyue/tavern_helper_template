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


def _hash_file(path: Path) -> dict[str, Any]:
    h256 = hashlib.sha256()
    hmd5 = hashlib.md5()
    size = 0
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h256.update(chunk)
            hmd5.update(chunk)
            size += len(chunk)
    return {"sha256": h256.hexdigest(), "md5": hmd5.hexdigest(), "size": size}


def _sha256(path: Path) -> str:
    return _hash_file(path)["sha256"]


def _state_file(ws: WorkspaceConfig) -> Path:
    return ws.derived_root / "_workspace" / "sync_state.json"


def _load_state(ws: WorkspaceConfig) -> dict[str, Any]:
    sf = _state_file(ws)
    if sf.is_file():
        return json.loads(sf.read_text(encoding="utf-8"))
    return {"synced_at": None, "git_heads": {}, "file_hashes": {}, "file_meta": {}}


def _save_state(ws: WorkspaceConfig, whitelist_file: Path) -> Path:
    git_heads: dict[str, str] = {}
    for n in ws.nodes.values():
        rdir = n.repo_dir(ws.root)
        if (rdir / ".git").exists():
            res = subprocess.run(["git", "-C", str(rdir), "rev-parse", "HEAD"], capture_output=True, text=True)
            if res.returncode == 0:
                git_heads[n.id] = res.stdout.strip()
    file_hashes: dict[str, str] = {}
    file_meta: dict[str, dict[str, Any]] = {}
    for line in whitelist_file.read_text(encoding="utf-8").splitlines():
        rel = line.strip()
        if not rel:
            continue
        fp = ws.root / rel
        if fp.is_file():
            meta = _hash_file(fp)
            file_hashes[rel] = meta["sha256"]
            file_meta[rel] = meta
    state = {
        "synced_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "workspace": ws.name,
        "git_heads": git_heads,
        "file_count": len(file_hashes),
        "file_hashes": file_hashes,
        "file_meta": file_meta,
    }
    sf = _state_file(ws)
    sf.parent.mkdir(parents=True, exist_ok=True)
    sf.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    return sf


def save_sync_state(ws: WorkspaceConfig, whitelist_file: Path) -> Path:
    return _save_state(ws, whitelist_file)


def _list_drive_remote_meta(ws: WorkspaceConfig) -> tuple[bool, dict[str, dict[str, Any]], str]:
    """Fetch remote MD5+size manifest in a single fast-list API call (fail-closed on error)."""
    res = subprocess.run(
        [
            "rclone", "lsjson", "--files-only", "--recursive", "--fast-list", "--hash",
            "--drive-skip-gdocs",
            "--exclude", "_trash/**", "--exclude", "Releases/**",
            ws.drive_remote,
        ],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        return False, {}, (res.stderr or res.stdout).strip()
    try:
        items = json.loads(res.stdout or "[]")
    except json.JSONDecodeError as exc:
        return False, {}, f"Invalid rclone lsjson output: {exc}"
    out: dict[str, dict[str, Any]] = {}
    for it in items:
        rel = str(it.get("Path") or "").replace("\\", "/").strip("/")
        if not rel:
            continue
        hashes = it.get("Hashes") or {}
        md5 = str(hashes.get("md5") or hashes.get("MD5") or "").lower()
        out[rel] = {"md5": md5, "size": int(it.get("Size", -1))}
    return True, out, ""


def inspect_drive_changes(ws: WorkspaceConfig, whitelist_file: Path) -> dict[str, Any]:
    """3-way compare Local <-> Baseline (sync_state.json) <-> Drive using MD5+size."""
    ok, remote_meta, err = _list_drive_remote_meta(ws)
    if not ok:
        return {"ok": False, "error": err}

    prev = _load_state(ws)
    base_meta: dict[str, dict[str, Any]] = prev.get("file_meta") or {}
    wl = [ln.strip() for ln in whitelist_file.read_text(encoding="utf-8").splitlines() if ln.strip()]
    wl_set = set(wl)

    local_meta: dict[str, dict[str, Any]] = {}
    for rel in wl:
        fp = ws.root / rel
        if fp.is_file():
            local_meta[rel] = _hash_file(fp)

    drive_only_new: list[str] = []
    drive_modified: list[str] = []
    local_modified: list[str] = []
    conflicts: list[str] = []

    all_keys = sorted(wl_set | set(remote_meta.keys()))
    for rel in all_keys:
        loc = local_meta.get(rel)
        rem = remote_meta.get(rel)
        bas = base_meta.get(rel)

        if rem is not None and loc is None:
            if bas is None and rel not in wl_set:
                drive_only_new.append(rel)
            continue
        if rem is None and loc is not None:
            local_modified.append(rel)
            continue
        if rem is None or loc is None:
            continue

        loc_eq_rem = (rem["md5"] and loc["md5"] == rem["md5"]) or (not rem["md5"] and loc["size"] == rem["size"])
        if loc_eq_rem:
            continue

        if bas and bas.get("md5"):
            loc_changed = loc["md5"] != bas["md5"]
            rem_changed = (rem["md5"] != bas["md5"]) if rem["md5"] else (rem["size"] != bas.get("size"))
            if loc_changed and rem_changed:
                conflicts.append(rel)
            elif rem_changed:
                drive_modified.append(rel)
            elif loc_changed:
                local_modified.append(rel)
            else:
                conflicts.append(rel)
        else:
            # No common-ancestor MD5 baseline: treat divergence conservatively as conflict (never overwrite blindly)
            conflicts.append(rel)

    return {
        "ok": True,
        "has_baseline": bool(base_meta),
        "drive_only_new": drive_only_new,
        "drive_modified": drive_modified,
        "local_modified": local_modified,
        "conflicts": conflicts,
    }


def safe_drive_pull(ws: WorkspaceConfig, whitelist_file: Path) -> int:
    """Pull Drive mirror into isolated staging dir under Derived/ and report 3-way diff (never overwrites workspace)."""
    if not ws.drive_remote:
        print("[FAIL] drive.remote missing in workspace.yaml", file=sys.stderr)
        return 1
    day = dt.datetime.now().strftime("%Y-%m-%d")
    stage_dir = ws.derived_root / "_workspace" / f"drive_pull_{day}"
    stage_dir.mkdir(parents=True, exist_ok=True)

    rc = subprocess.run([
        "rclone", "copy", ws.drive_remote, str(stage_dir),
        "--drive-skip-gdocs", "--fast-list",
        "--exclude", "Releases/**", "--exclude", "_trash/**",
        "--transfers", "64", "--checkers", "64",
        "--drive-chunk-size", "64M", "--drive-upload-cutoff", "64M", "--buffer-size", "64M",
        "--stats-one-line", "-v",
    ]).returncode
    if rc != 0:
        return rc

    prev = _load_state(ws)
    base_hashes: dict[str, str] = prev.get("file_hashes") or {}
    report: dict[str, list[str]] = {"drive_new": [], "drive_modified": [], "local_modified": [], "conflicts": []}

    for sf in sorted(stage_dir.rglob("*")):
        if not sf.is_file():
            continue
        rel = sf.relative_to(stage_dir).as_posix()
        lf = ws.root / rel
        sh = _sha256(sf)
        if not lf.is_file():
            report["drive_new"].append(rel)
            continue
        lh = _sha256(lf)
        if sh == lh:
            continue
        bh = base_hashes.get(rel)
        if bh:
            loc_chg = lh != bh
            drv_chg = sh != bh
            if loc_chg and drv_chg:
                report["conflicts"].append(rel)
            elif drv_chg:
                report["drive_modified"].append(rel)
            else:
                report["local_modified"].append(rel)
        else:
            report["conflicts"].append(rel)

    report_file = stage_dir / "_pull_report.json"
    report_file.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"[SAFE PULL STAGED] {stage_dir} (workspace untouched)")
    for k, vals in report.items():
        print(f"  {k}: {len(vals)}")
        for v in vals[:15]:
            print(f"    - {v}")
        if len(vals) > 15:
            print(f"    ... ({len(vals) - 15} more)")
    print(f"Full report: {report_file}")
    print("Apply Drive edits onto a review branch (drive-YYYYMMDD) after manual diff; never overwrite main directly.")
    return 1 if report["conflicts"] else 0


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

    # 2. Pre-flight 3-way Drive baseline guard (blocks silent overwrite of Drive-side edits)
    diff_info = inspect_drive_changes(ws, whitelist_file)
    if not diff_info["ok"]:
        print(f"[BLOCKED] Failed to inspect Drive mirror metadata (fail-closed): {diff_info['error']}", file=sys.stderr)
        return 1
    if diff_info["drive_modified"] or diff_info["conflicts"]:
        print(
            f"[BLOCKED] Drive-side changes/conflicts detected against baseline "
            f"(drive_modified={len(diff_info['drive_modified'])}, conflicts={len(diff_info['conflicts'])}). "
            f"Run `tavern-cli drive pull` to inspect in Derived/ staging before pushing.",
            file=sys.stderr,
        )
        for grp in ("conflicts", "drive_modified"):
            for item in diff_info[grp][:20]:
                print(f"  [{grp.upper()}] {item}", file=sys.stderr)
        return 1

    # 3. Full-speed Local -> Drive whitelist copy (preserves native Google Docs, zero --tpslimit)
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
