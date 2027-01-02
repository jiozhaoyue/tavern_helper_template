# RFC: Recursive Nested Entity Paths and Declarative `forbidden_terms` Gate

- **Status**: Accepted（2026-12-30 单测 3/3 与 `just check-all` 7 项目通过）
- **Scope**: `tavern_cli/cli.py`, `docs/cli.md`, `tests/test_cli_nested_and_forbidden.py`

## 1. 背景与问题

1. `tavern_cli` 目前多处假设实体目录深度固定为 2 级（`entities/<domain>/<entity_id>/`）。当作品需要按媒介、卷/季与话数建立可独立绿灯触发的叠层实体（如 `entities/events/canon/tv/s1/e01/base.yaml` 或 `entities/events/canon/manga/vol_1/ch_01/base.yaml`）时，现有遍历无法识别递归实体，也无法在 `index.yaml` 中输出对应嵌套文件夹。
2. `project.yaml` 目前仅支持 `forbidden_names`（用于阻断硬编码主角名），且在 `nsfw` 文件上跳过扫描；缺少跨 SFW/NSFW 生效、可配置字词与替换值校验的声明式 `forbidden_terms` 硬门禁（fail-closed）。

## 2. 设计方案

1. **递归实体发现 `_iter_entity_dirs(dom_dir)`**：
   - 若子目录直接包含 `base.yaml`、`nsfw.yaml` 或 `layers/`、`stages/`、`branches/` 目录，则判定为实体叶目录，其 `entity_id` 为相对 `dom_dir` 的 POSIX 路径（例如 `gotoh_hitori` 或 `canon/tv/s1/e01`）；容器中间目录不作为独立实体。
   - 保持对所有既有 2 级实体的 100% 向后兼容。
   - 同步替换 `collect_entities`、`resolve_entity`、`cmd_sync_schema`、`_build_single_project`（含 `index.yaml` 按 `domain/<parent>` 分组输出）、`render_entities_and_branches_doc` 与 `check_single_project`（含 `stack` 层存在性检查改按实体目录精确匹配 `ent_dir / f"{layer_key}.yaml"`）。
   - `strict_underscore` 命名规则逐段校验 `entity_id` 的各路径段。

2. **声明式 `forbidden_terms` 硬门禁（fail-closed）**：
   - 在 `project.yaml` 读取可选字段 `forbidden_terms`（列表；元素可为字面字符串或 `{pattern, regex, reason}` 映射）。配置类型非法或正则编译失败直接报错退出，不静默放行。
   - 校验范围：
     - `entities/**/*.yaml`（全量键名与字符串值，含 `nsfw` 文件，无豁免）；
     - `src/**/*.{json,yaml}`（键名与字符串值，豁免 `findRegex` 与 `scriptName` 字段以便合法替换正则声明匹配目标，但严格检查 `replaceString` 不得生成违禁词）。
   - 命中的任何条目计入 `errors` 并返回非 0 退出码。

## 3. 验证策略

- 新增 `tests/test_cli_nested_and_forbidden.py`（纯 `tmp_path` 单元测试，覆盖：嵌套实体识别/合并/构建/docs-gen、容器目录不误报、`forbidden_terms` 字面量与正则拦截、`replaceString` 拦截、`findRegex` 豁免、畸形配置 fail-closed）。
- 在 `/mnt/S770M/Project-Tavern` 全量运行 `just sync-blueprint-check && just check-all` 验证零回归。
