# StageDog 上游同步与许可规范

> 状态：正式生效

## 1. 许可边界

- 上游 `StageDog/tavern_helper_template` 与 `StageDog/tavern_sync` 均采用 `PolyForm Noncommercial License 1.0.0`。
- 本 fork 延续 `PolyForm Noncommercial License 1.0.0`（见 `LICENSE` 与 `NOTICE_MATRIX.md`）。
- 允许非商用修改与公开分发。
- 禁止商用。
- 禁止改换或转授为 MIT、Apache-2.0、GPL。

## 2. 上游自动更新规则

- `upstream` 远端只读指向 `https://github.com/StageDog/tavern_helper_template.git`。
- `.github/workflows/sync_template.yaml` 必须保持 `is_force_deletion: false`。
- `.github/.templatesyncignore` 必须保护以下全部叠加路径：
  - `.github/workflows`
  - `@types`
  - `dist`
  - `README.md`
  - `MATRIX_README.md`
  - `NOTICE_MATRIX.md`
  - `pyproject.toml`
  - `schemas/**`
  - `tavern_cli/**`
  - `.trellis/**`
  - `docs/**`
  - `examples/**`
  - `entities/**`
  - `branches/**`
  - `originals/**`
  - `project.yaml`
  - `justfile`
  - `.ignore`
  - `.rgignore`
  - `.fdignore`

## 3. 冲突处理

- 每日自动同步 PR 仅合入上游无冲突变更。
- 任何触及 `package.json`、`webpack.config.ts` 或 `tavern_sync.mjs` 的上游变更须待 `bundle` 与 `ci` 双工作流全绿后方可合入。
