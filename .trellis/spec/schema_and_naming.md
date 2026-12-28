# Schema 原子键名与命名规范

> 状态：正式生效

## 1. 原子键名铁律

- YAML 键名（含 Schema 与全部实体映射键）禁止使用捆绑连词 `与`、`和`、`及`、`或`。
- 每个键只表达单一职责。
- 正常词汇中的单字（如 `参与`、`涉及`）允许保留。
- 违反规则时由 `tavern-cli check` 直接 `[FAIL]` 阻断。

## 2. `base.yaml` 严格同构

- `base.yaml` 必须包含对应域 Schema 的全部键（缺失即报错）。
- `base.yaml` 禁止包含 Schema 未登记的多余键或旧迁移键（多余即报错）。
- 稀疏层（`layers/`、`stages/`、`branches/`）只写变化字段，禁止空对象 `{}`。

## 3. 命名规则（`strict_underscore`）

- 词组内部统一使用下划线 `_` 连接。
- 示例：`gotoh_hitori`、`harbor_cafe`、`realism_dark.yaml`、`early_intimacy.yaml`、`au_main.yaml`。
- 连字符 `-` 仅允许用于子父层级。
- 示例：`main-nsfw.yaml`（父项 `main.yaml` 必须存在）。
- 示例：`y2-h1.yaml`（匹配阶段前缀规则或父阶段存在）。
- 示例：`nsfw-mnp.yaml`（位于 `layers/` 且父前缀属于 `nsfw`、`sfw`、`au` 或存在父层）。
