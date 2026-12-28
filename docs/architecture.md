# 五域实体矩阵、原子 Schema 与命名铁律

## 一、目录结构

```text
<project>/
├── project.yaml          # 项目名、shared_root、naming_style、forbidden_names、placeholders
├── branches/             # 分支叠层清单（决定从底到顶的 stack 顺序）
├── entities/             # 五大标准实体域
│   ├── characters/<slug>/
│   ├── locations/<slug>/
│   ├── events/<slug>/
│   ├── relations/<slug>/
│   └── mechanics/<slug>/
├── originals/            # 永久只读人工手稿（chmod a-w）
├── docs/                 # 当前态文档（含自动生成的 entities_and_branches.md）
└── src/                  # StageDog 前端界面 / TS 脚本源码
```

每个实体目录下可包含：
- `base.yaml`：纯 SFW 通用底座（严格与对应域 Schema 齐平，零缺失、零多余旧键）。
- `nsfw.yaml`：紧邻 `base.yaml` 的角色隔离层（仅存 `私下暗涌`、`亲密图谱` 等敏感段落，仅 `*-nsfw` 分支挂载）。
- `layers/*.yaml`：稀疏可复用叠层（只写改动字段）。
- `stages/*.yaml`：时间阶段差分层（`--stage <name>` 叠加）。
- `branches/*.yaml`：平行分支差分层（随 `branches/<name>.yaml` 的 `stack` 叠加）。

## 二、合并语义

- 字典递归深合并（同名键覆盖，不同名保留）。
- 列表默认追加，显式支持 `$replace` / `$remove` / `$append`。
- `null` 或 `$disable: true` 删除对应字段或禁用条目。

## 三、原子键名与命名铁律

1. **原子键名**：YAML 键名禁止使用捆绑连词 `与`/`和`/`及`/`或`（正常词汇如 `参与`、`涉及` 允许）。
2. **命名铁律**：开启 `naming_style: strict_underscore` 后，词组内部统一使用下划线 `_`（如 `realism_dark.yaml`、`harbor_cafe`、`au_main.yaml`）；连字符 `-` 仅用于子父层级（如 `main-nsfw.yaml`、`y2-h1.yaml`、`nsfw-mnp.yaml`）。
3. **可变占位符**：正本统一使用 `{{user}}`（留给 SillyTavern 运行期）与 `project.yaml` 的 `placeholders:` 声明（如 `{{guide_name}}`）。构建时自动回退默认值并将 `aliases` 全部注入触发关键字；`--set key=value` 可随时覆盖。
