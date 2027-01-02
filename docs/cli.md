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
| `tavern-cli init-project <dir> [--name N] [--universe U] [--shared-root P] [--rating sfw\|nsfw] [--tool-ref REF] [--with-ci]` | 从 `project_templates/` 生成薄实例骨架（零工具重复拷贝） |
| `tavern-cli sync-blueprint [<project> \| --all] [--check]` | 按共享 `blueprint.yaml` 非破坏同步/校验项目群的槽位、阶段、分支与字段空壳 |
| `tavern-cli workspace {list,status,graph,doctor}` | 管理 `workspace.yaml` 节点、依赖图与全白名单巡检（强制外部 `tool_root`/`skills_sources`、阻断未登记 `.git` 与顶层条目、核对 `[[maintained_repos]]`） |
| `tavern-cli drive {whitelist,diff,push,pull}` | 白名单全速同步 Google Drive（`push` 前强制 `check --all` + MD5 基线防覆盖；`pull` 仅拉入 `Derived/_workspace/drive_pull_YYYY-MM-DD/` 隔离区） |
| `tavern-cli sync {status,plan,all [--prune-stale]}` | 本地 ⇄ GitHub ⇄ Google Drive 三端确定性同步协调器（推送前强制 MD5/size 三方冲突阻断） |

## 机械门禁清单

1. 零软链；`originals/`（排除 `README.md`）只读；
2. SSOT `entries/` 禁止手写野 `.md`；`entities/` 禁止非 `.yaml`；
3. 实体域必须合法且非空，稀疏层禁空 `{}`；
4. 全量 YAML 语法与顶层映射校验；
5. 全局与本地 Schema 禁复合连词键（`与`/`和`/`及`/`或`）；
6. `base.yaml` 与 Schema 严格同构（禁缺失键 + 禁多余旧键）；
7. `naming_style: strict_underscore` 下强制词组 `_`、子父 `-`；
8. 禁 `project.yaml` `forbidden_names` 声明的硬编码主角名（覆盖 `entities/**/*.yaml` 含 `nsfw` 文件、未挂载 `@oc_` 的 `branches/*.yaml` 及镜像 `Characters/`、`Regex/`、`Scripts/`，键值双扫）；
8b. 禁 `project.yaml` `forbidden_terms` 声明的全局违禁词与正则（全量覆盖 `entities/**/*.yaml` 含 `nsfw` 文件、`branches/*.yaml`，以及 `src/`、`Characters/`、`Regex/`、`Scripts/` 下的 `.json`/`.yaml` 含 `replaceString`、豁免 `findRegex`/`scriptName`；畸形配置 fail-closed）；
9. 禁重复宏（如 `{{user}}{{user}}`）、未闭合宏、未声明宏；
10. 禁列表缩进串行拼接与 SillyTavern 运行时参数混入 SSOT；
11. 支持 `entities/<domain>/.../<entity_id>/` 任意层级嵌套实体（`build` 输出嵌套 `index.yaml` 文件夹名）；`external_roots` 路径与 `stack` 每一层必命中 ≥1 个真实 YAML；
12. SFW 分支与导出正文零 `isolation.scope_value` 实体与零 `isolation.nsfw_keys` / `isolation.leak_keywords` 渗漏（全部由 `project.yaml` 配置驱动，底座零作品词硬编码）；
13. 动态依赖图隔离校验：无 `depends_on` 的独立节点禁在 `branches/` 引用 `@node:`、`shared:` 或 `external_roots:`，且自动由 `workspace.yaml` 其余节点动态读取 `project.yaml` 的 `name` 与 `slot_labels` 校验零跨节点泄漏（无需手写兄弟仓名黑名单）。

### Standalone Single-Repo CI (`--standalone`)

`tavern-cli check <project> --standalone` and `tavern-cli build <project> --branch <branch> --standalone` allow single-repo CI runners (where sibling external roots such as `../_shared` or `@node_id` are not checked out and Git checkout resets `originals/` write bits to `0644`) to validate and compile the repo's own entities and branches cleanly.
