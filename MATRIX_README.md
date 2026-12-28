# tavern_matrix

基于 **StageDog（[`tavern_helper_template`](https://github.com/StageDog/tavern_helper_template) + [`tavern_sync`](https://github.com/StageDog/tavern_sync)）** 零魔改叠加的多分支 SillyTavern 世界书与角色卡治理框架。

## 核心理念

1. **只叠加、不魔改上游**：保留 StageDog 前端 UI、TS 脚本、Zod MVU、`webpack` 与 `tavern_sync` 打包/双向同步能力；通过 `.github/.templatesyncignore` 保护自有真源（并关闭 `is_force_deletion`），持续自动拉取上游模板更新。
2. **五域实体矩阵（零双轨）**：直接以纯文本 YAML 维护 `entities/{characters,locations,events,relations,mechanics}/<slug>/`，通过 `base.yaml` + `layers/` + `stages/` + `branches/` 确定性叠合；触发策略与蓝绿灯只在编译期生成。
3. **原子键名 + 严格同构**：YAML 键名严禁捆绑连词（`与`/`和`/`及`/`或`），`base.yaml` 与 Schema 严格齐平（零缺失、零多余旧键）。
4. **命名铁律**：词组内部统一使用下划线 `_`（如 `realism_dark.yaml`、`harbor_cafe`、`au_main.yaml`）；连字符 `-` 仅用于子父层级（如 `main-nsfw.yaml`、`y2-h1.yaml`、`nsfw-mnp.yaml`）。
5. **同目录 SFW / NSFW 隔离**：不拆碎角色耦合；将敏感段落放在紧邻 `base.yaml` 的同目录 `nsfw.yaml`，配合 `.ignore`/`.rgignore`/`.fdignore` 与构建/导出双重门禁，确保 SFW 任务与导出包零渗漏。
6. **可变占位符与去硬编码**：正本统一使用 `{{user}}`（留给酒馆运行期）与 `project.yaml` 声明的自定义占位符（如 `{{guide_name}}`），构建时自动回退默认值并注入全部触发别名，也可通过 `--set key=value` 随时覆盖。

## 快速上手

```bash
pip install -e .
tavern-cli check examples/minimal_demo
tavern-cli docs-gen examples/minimal_demo --check
tavern-cli build examples/minimal_demo --branch main
tavern-cli build examples/minimal_demo --branch main --set guide_name=自定义名字
tavern-cli build examples/minimal_demo --branch main-nsfw
tavern-cli bundle examples/minimal_demo --branch main --tavern-sync /path/to/tavern_sync.mjs
```

## 文档

- [docs/README.md](./docs/README.md)：文档总索引
- [docs/architecture.md](./docs/architecture.md)：五域实体矩阵、叠层合并与原子 Schema 规范
- [docs/stagedog_overlay.md](./docs/stagedog_overlay.md)：StageDog 叠加与自动拉取上游更新指南
- [docs/isolation.md](./docs/isolation.md)：同目录 SFW / NSFW 防误读与隔离规范
- [docs/sync_3way.md](./docs/sync_3way.md)：GitHub ⇄ Google Drive ⇄ 本地三端同步说明
- [docs/cli.md](./docs/cli.md)：`tavern-cli` 命令手册

## 许可证

**PolyForm Noncommercial License 1.0.0**（见 [LICENSE](./LICENSE) 与 [NOTICE.md](./NOTICE.md)）。
允许非商用修改与公开分发，禁止商用与改换/转授为 MIT / Apache-2.0 / GPL。
