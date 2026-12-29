# 三端同步规范

> 状态：正式生效

## 1. 权威分工

- GitHub：受控纯文本主账本、版本历史、PR 审阅、CI 门禁。
- 本地：编辑、门禁校验、`tavern-cli build` 与 `tavern_sync.mjs bundle` 编译。
- Google Drive：跨端查阅、移动端轻改暂存、成品归档镜像。

## 2. 强制红线

- 严禁使用 `rclone bisync` 自动双向写入工作区。
- 严禁使用 `rclone mount` 直接写入工作区。
- 严禁在 `rclone` 同步命令中加入 `--tpslimit` 人为限速。
- `tavern-cli drive push` 与 `sync all` 必须先执行 `tavern-cli check --all`，并通过单次 `rclone lsjson --fast-list --hash` 抓取远端 MD5/size 与 `Derived/_workspace/sync_state.json` 基线哈希比对；检测到远端新增/修改、冲突或元数据拉取失败即 fail-closed 中止推送。
- `tavern-cli drive pull` 严禁直接覆盖工作区，必须拉入隔离目录 `Derived/_workspace/drive_pull_YYYY-MM-DD/` 并生成 `_pull_report.json` 分类报告；经人工 diff 与临时分支 `drive-YYYYMMDD` 过 `check` 后再合入 `main`。
- 禁止无确认 `rclone sync --delete`；淘汰文件统一移入云端回收目录。
