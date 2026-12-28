# 同目录 SFW / NSFW 隔离与防误读规范

## 设计目标

在不拆碎角色内部耦合的前提下，保证 **SFW 任务不误读 NSFW 文件、SFW 分支与导出包零 NSFW 渗漏**。

## 四道防线

1. **同目录分文件（好写）**：每个角色目录保留 `base.yaml`（纯 SFW）与紧邻的 `nsfw.yaml`（仅存 `私下暗涌`、`亲密图谱`），以及可选的 `layers/nsfw-*.yaml`。
2. **默认搜索排除（搜不到）**：仓库根目录置放 `.ignore` / `.rgignore` / `.fdignore`，默认排除 `nsfw.yaml`、`*nsfw*.yaml`、`**/nsfw/**`（不影响 Git 版本跟踪）。
3. **SFW 构建硬阻断（混不出去）**：非 `nsfw` 分支在内存态全量合并解析，若出现 `作用域: nsfw_only` 实体或 `专项控制面挂载`/`私下暗涌`/`亲密图谱` 任一键直接 `[FAIL]`。
4. **导出期自检**：`export-md` 在写入最终 Markdown 前断言 SFW Part 1 正文零命中 NSFW 标记键，否则拒绝落盘。
