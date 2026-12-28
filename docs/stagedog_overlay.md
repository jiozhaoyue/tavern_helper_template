# StageDog 叠加仓运维指南

## 一、核心理念（Lore-as-Code）

1. **只改叠加层，不动上游源码**：保留 `StageDog/tavern_helper_template`（脚本、前端 UI、Zod MVU、`webpack`）与 `StageDog/tavern_sync`（`list`/`pull`/`push`/`watch`/`bundle`）全部原生能力，仅叠加本套 `entities/` + `tavern-cli` 校验与合成层。
2. **五域实体矩阵**：所有内容直接按 `entities/{characters,locations,events,relations,mechanics}/<slug>/` 维护纯文本 YAML；同一实体内通过 `base.yaml`（通用 `{{user}}` 底座）+ `layers/`（稀疏复用层）+ `stages/`（阶段层）+ `branches/`（平行分支）确定性叠合。
3. **原子键名**：YAML 键名禁止使用捆绑连词（`与`/`和`/`及`/`或`），`base.yaml` 键集合必须与 Schema 严格相等（既禁缺失键，也禁多余旧键）。
4. **命名铁律**：词组内部统一使用下划线 `_`（如 `realism_dark.yaml`、`gotoh_hitori`、`au_main.yaml`）；连字符 `-` 仅允许用于子父层级（如 `main-nsfw.yaml`、`y2-h1.yaml`、`nsfw-mnp.yaml`）。
5. **占位符解耦**：正本严禁写死任何原创主角姓名，统一使用 `{{user}}`；可变配角名（如 `{{pa_name}}`）在 `project.yaml` 声明默认值与触发别名，构建时可通过 `--set pa_name=新名字` 覆盖，不设则自动回退默认值并保留全部别名触发。

## 二、SFW / NSFW 隔离（不拆碎角色耦合）

- 单角色仍保留在同一文件夹，避免割裂人设耦合。
- 独立 NSFW 模组（如 `layers/nsfw-mnp.yaml`、`branches/main-nsfw.yaml`）与重度机制仓通过文件名显式标注。
- SFW 会话配合 `.rgignore` / `.fdignore` 与路径规则 Hook 拦截 `*nsfw*.yaml`、`/nsfw/`、`Assets/nsfw/`。
- `tavern-cli check --all` 与 `export-md` 在构建及导出期硬拦截 NSFW 串入 SFW 分支。

## 三、GitHub ⇄ Google Drive ⇄ 本地 三端同步原则

- **GitHub**：受控纯文本唯一主账本（历史版本、PR、CI 门禁）。
- **本地**：编辑、校验与 `tavern-cli build` / `tavern_sync bundle` 编译面。
- **Google Drive**：只读查阅、移动端轻改暂存与 `Releases/` 成品归档（严禁 `rclone bisync` / `rclone mount` 写工作区、严禁 `--tpslimit`、保护原生 Google Docs）。
- 推送前强制先过 `tavern-cli check --all`，任一门禁失败直接阻断。
