# GitHub ⇄ Google Drive ⇄ 本地 三端同步规范

## 权威分工

| 端 | 职责 | 边界 |
| :--- | :--- | :--- |
| **GitHub** | 纯文本真源主账本、版本历史、PR 与 CI 门禁 | 公开框架与私有作品分仓管理 |
| **本地** | 日常编辑、`tavern-cli check`、`build`/`bundle` 编译 | 重型原件与派生构建产物不入 Git |
| **Google Drive** | 跨端浏览、移动端轻改暂存与成品归档镜像 | 严禁 `rclone bisync` / `rclone mount` 写工作区，严禁 `--tpslimit` |

## 安全同步原则

1. **推送前强制过门禁 + 远端基线冲突拦截**：`tavern-cli drive push` 与 `sync all` 先执行 `check --all`，随后以单次 `rclone lsjson --recursive --fast-list --hash` 抓取 Drive 端 MD5/size，并与 `Derived/_workspace/sync_state.json`（含 `file_meta`）做三方比对；存在远端改写、双方冲突或远端枚举失败时 fail-closed 中止推送。
2. **基于共同祖先比对**：通过三端基线快照区分“仅本地改 / 仅 GitHub 改 / 仅 Drive 改 / 冲突”。
3. **Drive 拉回强制隔离（绝不直接覆盖工作区或 `main`）**：`tavern-cli drive pull` 只将远端拉入 `Derived/_workspace/drive_pull_YYYY-MM-DD/` 并生成 `_pull_report.json`；人工审过 diff 后再合入独立临时分支 `drive-YYYYMMDD`，过 `check` 后并入 `main` 推 GitHub。
4. **零误删**：删除操作统一移入云端回收目录 `_trash/YYYY-MM-DD/`，禁止无确认 `rclone sync --delete`。
5. **成品归档隔离**：打包发布产物只增不改放入 `Releases/<tag>/`（含 `SHA256SUMS`）。
