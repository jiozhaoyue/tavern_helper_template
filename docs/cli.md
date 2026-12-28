# `tavern-cli` 命令手册

## 子命令

| 命令 | 说明 |
| :--- | :--- |
| `tavern-cli sync-schema <project> [--domain D] [--dry-run]` | 无损补齐 `base.yaml` 缺失 Schema 键 |
| `tavern-cli check [<project> \| --all]` | 运行全量机械门禁（见下） |
| `tavern-cli preview <project> <dom>/<id> --branch <b> [--stage <s>] [--provenance] [--resolve] [--set k=v]` | 叠层预览与字段溯源 |
| `tavern-cli build <project> --branch <b> [--stage <s>] [--out DIR] [--set k=v]` | 编译生成 StageDog 原生 `index.yaml`、`tavern_sync.yaml` 与 `entries/` |
| `tavern-cli bundle <project> --branch <b> [--tavern-sync PATH] [--set k=v]` | 编译后调用 StageDog `tavern_sync.mjs bundle` 打包 `.json`/`.png` |
| `tavern-cli export-md <project> --branch <b> [--profile full\|compact] [--preset FILE] [--out FILE]` | 导出人类可读 Markdown 并执行 SFW 零泄漏自检 |
| `tavern-cli docs-gen <project> [--out FILE] [--check]` | 由 YAML 真源自动生成 `docs/entities_and_branches.md`（`--check` 防漂移） |
| `tavern-cli drive {whitelist,diff,push,pull}` | 白名单全速同步 Google Drive（`push` 前强制过 `check --all`） |

## 机械门禁清单

1. 零软链；`originals/`（排除 `README.md`）只读；
2. SSOT `entries/` 禁止手写野 `.md`；`entities/` 禁止非 `.yaml`；
3. 实体域必须合法且非空，稀疏层禁空 `{}`；
4. 全量 YAML 语法与顶层映射校验；
5. 全局与本地 Schema 禁复合连词键（`与`/`和`/`及`/`或`）；
6. `base.yaml` 与 Schema 严格同构（禁缺失键 + 禁多余旧键）；
7. `naming_style: strict_underscore` 下强制词组 `_`、子父 `-`；
8. 禁 `project.yaml` `forbidden_names` 声明的硬编码主角名（键值双扫）；
9. 禁重复宏（如 `{{user}}{{user}}`）、未闭合宏、未声明宏；
10. 禁列表缩进串行拼接与 SillyTavern 运行时参数混入 SSOT；
11. `external_roots` 路径与 `stack` 每一层必命中 ≥1 个真实 YAML；
12. SFW 分支与导出正文零 NSFW 键与零 `nsfw_only` 实体渗漏。
