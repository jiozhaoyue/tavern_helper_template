# minimal_demo 实体与分支总表（自动生成）

> 本文件由 `tavern-cli docs-gen` 直接从 `project.yaml`、`entities/`、`branches/` 自动生成，请勿手改。

## 可配置名字占位符

| 占位符 | 默认值 | 默认触发别名 |
| :--- | :--- | :--- |
| `{{guide_name}}` | 向导 | 向导、接待员、Guide |

## 实体矩阵清单

| 域 | 实体 ID | `base.yaml` | `layers/` | `stages/` | `branches/` |
| :--- | :--- | :---: | :--- | :--- | :--- |
| `characters` | `demo_guide` | 有 | - | - | - |
| `locations` | `harbor_cafe` | 有 | - | - | - |
| `mechanics` | `world_rules` | 有 | - | - | - |

## 分支叠层清单

| 分支 | 说明 | `stack` 叠加顺序 |
| :--- | :--- | :--- |
| `main-nsfw` | 主线 + 同目录隔离 NSFW 示例 | `base` → `nsfw` |
| `main` | 纯 SFW 主线示例 | `base` |
