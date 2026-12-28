# SFW / NSFW 隔离规范

> 状态：正式生效

## 1. 目录粒度

- 单个角色保留在同一目录，避免割裂人设耦合。
- `base.yaml` 仅保留 SFW 设定。
- `私下暗涌`、`亲密图谱` 等敏感段落置于紧邻 `base.yaml` 的同目录 `nsfw.yaml`。
- 独立专项模组使用 `layers/nsfw-*.yaml`。

## 2. 检索排除

- 仓根放置 `.ignore`、`.rgignore`、`.fdignore`。
- 默认排除 `nsfw.yaml`、`*nsfw*.yaml`、`**/nsfw/**`。
- 上述忽略文件不影响私有 Git 仓对 `nsfw.yaml` 的正常版本跟踪。

## 3. 构建与导出硬断言

- 非 `nsfw` 命名的分支在内存态全量合并解析时，出现 `nsfw_only` 实体或 `专项控制面挂载`、`私下暗涌`、`亲密图谱` 任一键直接 `[FAIL]`。
- `export-md` 在写盘前再次断言 Part 1 正文零出现上述标记。
- `tavern-cli check` 跳过对 `*nsfw*.yaml` 正文的宏与禁名回显扫描，防止敏感正文进入报错日志。
