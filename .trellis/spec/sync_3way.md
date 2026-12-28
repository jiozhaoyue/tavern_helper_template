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
- `tavern-cli drive push` 必须先执行 `tavern-cli check --all`，任一报错直接中止推送。
- 移动端在 Drive 修改的文件拉回本地临时分支，过 `check` 并确认 diff 后才允许合入 `main`。
- 禁止无确认 `rclone sync --delete`；淘汰文件统一移入云端回收目录。
