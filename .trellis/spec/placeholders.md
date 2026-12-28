# 占位符与去硬编码规范

> 状态：正式生效

## 1. 主角占位符

- 所有实体真源统一使用 `{{user}}` 占位。
- 严禁在实体正本中硬编码任何原创主角姓名。
- `project.yaml` 通过 `forbidden_names` 列表登记禁用名。
- `tavern-cli check` 对键名与字符串值双向扫描禁用名，命中即 `[FAIL]`。
- 构建期保留 `{{user}}`、`{{char}}` 原样输出给 SillyTavern 运行期替换。

## 2. 可变配角名占位符

- 在 `project.yaml` 的 `placeholders` 节声明可变名键、`default` 默认值与 `aliases` 触发别名。
- 构建时若未指定覆写值，则自动渲染为 `default`。
- 构建时可通过 `branches/*.yaml` 的 `placeholders` 或 CLI `--set key=value` 覆写。
- 无论是否覆写，只要该实体标识段引用了占位符，构建器都会把当前值、`default` 与全部 `aliases` 注入 StageDog 触发关键字。

## 3. 宏卫生门禁

- 禁止重复连续宏（如 `{{user}}{{user}}`）。
- 禁止未闭合的 `{{` 或 `}}`。
- 禁止未在 `project.yaml` `placeholders` 中声明的自定义 `{{...}}`。
