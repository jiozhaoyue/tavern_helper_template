# 架构规范

> 状态：正式生效

## 1. 上游叠加边界

- 本仓直接 fork 自 `StageDog/tavern_helper_template`。
- 前端界面（Vue 3 / Pinia / Tailwind）、脚本（TS）、Zod MVU `schema.ts`、`webpack` 构建与 `tavern_sync.mjs` 原生保持不变。
- 本仓只叠加 `schemas/`、`tavern_cli/`、`.trellis/`、`docs/`、`examples/` 与忽略规则。
- 严禁修改 StageDog 源码实现来绕过扩展点。

## 2. 五域实体矩阵

- 内容真源统一为纯文本 YAML，落盘 `entities/<domain>/<slug>/`。
- 五个标准域固定为 `characters`、`locations`、`events`、`relations`、`mechanics`。
- 禁止维护“叙事文档 → 手抄世界书”双轨。
- 禁止在源 YAML 中写入 SillyTavern 运行时触发参数（蓝绿灯、扫描深度、sticky、cooldown 等）。

## 3. 叠层顺序

- `base.yaml`：纯 SFW 通用底座，键集合与对应域 Schema 严格相等。
- `layers/*.yaml`：稀疏可复用覆盖层，只写变动字段。
- `nsfw.yaml`：角色紧邻隔离层，仅在 `*-nsfw` 分支清单挂载。
- `stages/*.yaml`：时间阶段差分层，通过 `--stage` 叠入。
- `branches/*.yaml`（实体内）：平行分支差分层，随根 `branches/<name>.yaml` 的 `stack` 叠入。

## 4. 合并语义

- 字典递归深合并。
- 列表默认追加去重，显式支持 `$replace`、`$remove`、`$append`。
- `null` 或 `$disable: true` 删除对应字段或禁用条目。
