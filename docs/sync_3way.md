# GitHub ⇄ Google Drive ⇄ 本地 三端同步规范

## 权威分工

| 端 | 职责 | 边界 |
| :--- | :--- | :--- |
| **GitHub** | 纯文本真源主账本、版本历史、PR 与 CI 门禁 | 公开框架与私有作品分仓管理 |
| **本地** | 日常编辑、`tavern-cli check`、`build`/`bundle` 编译 | 重型原件与派生构建产物不入 Git |
| **Google Drive** | 跨端浏览、移动端轻改暂存与成品归档镜像 | 严禁 `rclone bisync` / `rclone mount` 写工作区，严禁 `--tpslimit` |

## 安全同步原则

1. **推送前强制过门禁**：`tavern-cli drive push` 先执行 `check --all`，任一门禁失败直接中止。
2. **基于共同祖先比对**：通过三端基线快照区分“仅本地改 / 仅 GitHub 改 / 仅 Drive 改 / 冲突”。
3. **Drive 改动绝不直接覆盖 `main`**：移动端在 Drive 修改的文件拉回独立临时分支 `drive-YYYYMMDD`，经 `check` 与人工 diff 后再合入 `main` 并推 GitHub。
4. **零误删**：删除操作统一移入云端回收目录 `_trash/YYYY-MM-DD/`，禁止无确认 `rclone sync --delete`。
5. **成品归档隔离**：打包发布产物只增不改放入 `Releases/<tag>/`（含 `SHA256SUMS`）。
