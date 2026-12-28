# Schema 演进与无损迁移指南

1. 先修改 `schemas/<domain>.yaml`，确认键名不含 `与`、`和`、`及`、`或`。
2. 运行 `python3 -m tavern_cli sync-schema <project> --dry-run` 预览待补字段。
3. 确认无误后执行 `python3 -m tavern_cli sync-schema <project>` 无损补齐全部 `base.yaml`。
4. 若为键名重构（重命名旧键），先备份当前 `entities/` 至独立归档目录，再通过确定性脚本迁移旧键值到新键并移除旧键。
5. 运行 `python3 -m tavern_cli check <project>`，确保 `0 compound keys` 与 `0 extra base keys`。
6. 运行 `python3 -m tavern_cli docs-gen <project>` 更新自动生成表。
7. 同步更新 `.trellis/spec/schema_and_naming.md` 与 `docs/architecture.md`，避免规范与代码漂移。
