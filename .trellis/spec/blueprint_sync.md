# 项目群蓝图同步规范（Universe Blueprint）

> 状态：正式生效

## 1. 解决什么问题

多作品共享宇宙（如乐队宇宙）要求全部成员仓在目录树、五域实体槽位、阶段切片（`y1`/`y2`/`y2-h1`/`y2-h2`/`y3`/`uni`）、平行分支（`canon_pure`/`main`/`main-asatsuki`/`main-nsfw`/`adult_first`/`early_intimacy`/`realism_dark`）与 Schema 字段上 **100% 同步一致**，同时各作品互不拷贝工具、不互覆正文、保留各自差异化 slug 与中文名。

## 2. 三层分工

1. **底座层（`sd fork`，零作品词）**：只提供 `tavern_cli/blueprint.py` 通用同步引擎、`schemas/*.yaml` 唯一字段真源与 `project_templates/` 薄实例模板。
2. **宇宙共享层（`<universe>/_shared/blueprint.yaml`）**：唯一声明该宇宙全部标准槽位、阶段、层、分支清单与薄实例文件。
3. **成员作品层（`<work>/project.yaml`）**：只声明 `tool_ref`、`blueprint`、`slot_map`（槽位 → 本作 slug，如 `characters.lead: iseri_nina`）、`slot_labels`（槽位 → 本作中文名）与可选 `skip_slots`；正文仍仅存于各自 `entities/` 中。

## 3. 正史原创主角单真源挂接

- 成员作品的 `entities/characters/protagonist/` 保留通用 `{{user}}` 稀疏层，不拷贝多份原创主角档案。
- `branches/main-asatsuki.yaml`（或同类分支）通过 `@<oc_node_id>:base` 直接叠加唯一原创角色仓真源，零复制、零硬编码。

## 4. 非破坏幂等命令

- `tavern-cli sync-blueprint <project>`：仅补齐缺失目录、缺失 `base.yaml` 空壳、缺失 Schema 字段、缺失层/阶段/分支清单；**绝不覆盖已有正文**。
- `tavern-cli sync-blueprint --all`：一键把共享蓝图变更下发给全宇宙全部成员仓。
- `tavern-cli sync-blueprint --all --check`：只读防漂移校验，任一成员缺失槽位、阶段、分支或字段直接退出非零。

## 5. 可复用单仓 CI 与 `--standalone` 模式

- 下游薄实例仓通过 `.github/workflows/project_ci.yaml` 调用底座仓 `.github/workflows/reusable_project_ci.yaml@main`，无需在下游仓重复维护 Python/Node 构建脚本。
- 单仓 CI 环境中未检出兄弟外部根（如 `../_shared` 或 `@oc_node_id`），且 Git 检出默认将 `originals/` 文件重置为 `0644` 写位；因此 `reusable_project_ci.yaml` 统一以 `tavern-cli check --standalone` 与 `tavern-cli build --standalone` 执行，在不破坏全工作区严格校验的前提下，保证单仓脱离所有兄弟仓仍可独立通过校验与构建闭环。
