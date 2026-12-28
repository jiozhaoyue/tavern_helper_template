# 双模式立体多项目工作区规范

> 状态：正式生效

## 1. 模式切换

- 存在 `workspace.yaml`（通过 `TAVERN_WORKSPACE_ROOT` 或向上查找）→ **多项目工作区模式**。
- 不存在 `workspace.yaml` → **单仓模板模式**（GitHub `Use this template` 开箱即用）。

## 2. 坐标与依赖图

- `workspace.yaml` 声明全部节点 `id`、`path`、可选 `project_subpath`、`kind`（`shared` / `work` / `oc` / `module`）、`rating`（`sfw` / `nsfw`）、`depends_on`、`git`、`remote`、`drive`。
- 跨项目叠层优先使用 `@<node_id>:<layer>`（由 `workspace.yaml` 解析），避免脆相对路径 `../../`。
- `tavern-cli workspace graph` 强制阻断依赖环、下层 `shared` 依赖 `work`、SFW 节点依赖 NSFW 节点。

## 3. 批量运行与汇总打包

- 支持短名 ID：`check <id>`、`build <id> --branch main`、`bundle <id> --branch main`。
- 支持分级过滤：`check --all --rating sfw`、`bundle --all --rating sfw`。
- `bundle --all` 将全部匹配项目编译产物汇总生成单份 `Derived/_workspace/tavern_sync.yaml`，并直接调用原生 `node tavern_sync.mjs bundle all`。
