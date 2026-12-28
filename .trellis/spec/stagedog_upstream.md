# StageDog 上游同步与许可规范

> 状态：正式生效

## 1. 许可边界

- 上游 `StageDog/tavern_helper_template` 与 `StageDog/tavern_sync` 均采用 `PolyForm Noncommercial License 1.0.0`。
- 本 fork 延续 `PolyForm Noncommercial License 1.0.0`（见 `LICENSE` 与 `NOTICE_MATRIX.md`）。
- 允许非商用修改与公开分发，禁止商用，禁止改换或转授为 MIT、Apache-2.0、GPL。

## 2. 单链上游同步规则

- **仅底座 fork 仓**对接上游 `StageDog/tavern_helper_template`（`upstream` 只读远端）；各具体项目仓严禁直连 `StageDog` 上游，避免双层 `sync_template.yaml` 与 `.templatesyncignore` 互冲。
- `.github/workflows/sync_template.yaml` 必须保持 `is_force_deletion: false`。
- `.github/workflows/bundle.yaml` 仅对底座仓自身启用 `Commit changes` / `autotag`，避免下游私有作品仓污染 `main` 与发版 tag。
- 底座 `.github/.templatesyncignore` 必须保护以下全部叠加与项目路径：
  - `.github/workflows`
  - `@types`
  - `dist`
  - `README.md`
  - `MATRIX_README.md`
  - `NOTICE_MATRIX.md`
  - `AGENTS.md`
  - `pyproject.toml`
  - `tavern_sync.yaml`
  - `schemas/**`
  - `tavern_cli/**`
  - `project_templates/**`
  - `.trellis/**`
  - `docs/**`
  - `examples/**`
  - `src/**`
  - `entities/**`
  - `branches/**`
  - `originals/**`
  - `project.yaml`
  - `justfile`
  - `.ignore`
  - `.rgignore`
  - `.fdignore`

## 3. 薄实例模板边界

- `project_templates/` 提供给具体项目仓的薄实例骨架与 `project.templatesyncignore` 与底座上游 ignore 名单物理分离。
- 项目仓通过 `.github/workflows/project_ci.yaml` 调用本仓 `.github/workflows/reusable_project_ci.yaml`（按 `tool_ref` 锁版本），不复制 `tavern_cli/`、`schemas/`、`@types/`、`node_modules/`、`tavern_sync.mjs`。

## 4. 冲突处理

- 每日自动同步 PR 仅合入上游无冲突变更。
- 任何触及 `package.json`、`webpack.config.ts` 或 `tavern_sync.mjs` 的上游变更须待 `bundle` 与 `ci` 双工作流全绿后方可合入。
