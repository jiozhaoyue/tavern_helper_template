# 双模式立体多项目工作区规范

> 状态：正式生效

## 1. 模式切换

- 存在 `workspace.yaml`（通过 `TAVERN_WORKSPACE_ROOT` 或向上查找）→ **多项目工作区模式**。
- 不存在 `workspace.yaml` → **单仓薄实例 / 单仓模板模式**。

## 2. 唯一底座 + 各项目薄实例（防重复、防打架）

- **唯一工具底座**：全机与全仓群仅维护 **1 份** `StageDog/tavern_helper_template` 的外部 fork 仓（登记于主机仓群白名单 `[[maintained_repos]]`，由 `workspace.yaml` 的 `tool_root` 外指引用，严禁放在作品工作区内部）。包含 `tavern_cli/`、`schemas/`、`@types/`、`tavern_sync.mjs`、`node_modules/`、`webpack.config.ts`、`project_templates/`、`.trellis/spec/`。
- **项目薄实例**：每个具体项目仓独立平级建仓（严禁嵌套 `.git` / `git submodule` 重复拷贝工具）：
  - 在 `project.yaml` 声明 `tool_ref: <owner>/<repo>@<ref>` 锁定底座版本；
  - 在 `project.yaml` 声明 `isolation:` 与 `export.compact:` 配置（底座零作品硬编码）；
  - 在 `.github/workflows/project_ci.yaml` 调用底座 Reusable Workflow `reusable_project_ci.yaml`；
  - 若项目有 TS/Vue 前端源码，通过 `SD_SRC_DIRS` / `SD_OUT_DIR` / `SD_SKIP_SYNC=true` 复用底座唯一 `node_modules/` 与 `webpack.config.ts`。
- `tavern-cli workspace doctor` 自动巡检（fail-closed）：强制 `tool_root` 与 `skills_sources` 位于工作区外部并登记于 `[[maintained_repos]]`；全盘扫描工作区顶层条目与全部 `.git` 阻断未登记野仓；校验断链、远端不匹配、嵌套 `.git`、缺失 `tool_ref` 及重复工具副本。

## 3. 坐标与依赖图

- `workspace.yaml` 声明全部节点 `id`、`path`、可选 `project_subpath`、`kind`（`shared` / `work` / `oc` / `module`）、`rating`（`sfw` / `nsfw`）、`depends_on`、`git`、`remote`、`drive`。
- 跨项目叠层优先使用 `@<node_id>:<layer>`（由 `workspace.yaml` 解析），避免脆相对路径 `../../`。
- `tavern-cli workspace graph` 强制阻断依赖环、下层 `shared` 依赖 `work`、SFW 节点依赖 NSFW 节点。

## 4. 批量运行与汇总打包

- 支持短名 ID：`check <id>`、`build <id> --branch main`、`bundle <id> --branch main`。
- 支持分级过滤：`check --all --rating sfw`、`bundle --all --rating sfw`。
- 新建项目统一走 `tavern-cli init-project <dir> --name <name> [--universe U] [--shared-root P] [--with-ci]`。
- `bundle --all` 将全部匹配项目编译产物汇总生成单份 `Derived/_workspace/tavern_sync.yaml`，并调用原生 `node tavern_sync.mjs bundle all`。
