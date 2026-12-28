# Trellis 规范总索引

> 状态：正式生效
> 真源位置：`.trellis/spec/`（受 `.github/.templatesyncignore` 保护，上游模板同步不覆盖）
> 面向读者：人类维护者与 Coding Agent

## 规范清单

- [architecture.md](./architecture.md)：StageDog 零魔改叠加架构、五域实体矩阵、叠层合并语义。
- [workspace_mode.md](./workspace_mode.md)：双模式控制器（单仓模板 + `workspace.yaml` 立体多项目依赖图与汇总打包）。
- [blueprint_sync.md](./blueprint_sync.md)：项目群共享蓝图（槽位映射、阶段/分支齐平、非破坏同步与防漂移校验）。
- [schema_and_naming.md](./schema_and_naming.md)：原子键名禁令、`strict_underscore` 命名规则、`base.yaml` 严格同构。
- [isolation.md](./isolation.md)：同目录 `nsfw.yaml` 隔离、搜索忽略文件、构建与导出双断言。
- [placeholders.md](./placeholders.md)：`{{user}}` 保留规则、可变角色名占位符、默认触发别名注入。
- [stagedog_upstream.md](./stagedog_upstream.md)：上游同步边界、`is_force_deletion: false`、`PolyForm Noncommercial 1.0.0` 合规声明。
- [sync_3way.md](./sync_3way.md)：GitHub、本地、Google Drive 三端职责边界与推送前置门禁。
- [skills_harness.md](./skills_harness.md)：多 Harness 技能镜像拉取、项目级隔离分发与全宿主一致性校验。

## 配套指南与人类文档

- 实操指南：[.trellis/guides/index.md](../guides/index.md)
- 面向用户的长期文档：[docs/README.md](../../docs/README.md)
- 维护手册：[docs/maintenance.md](../../docs/maintenance.md)
