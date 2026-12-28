# 新建项目指南

1. 在 GitHub 点击本仓 `Use this template` 创建新项目仓（遵循 `PolyForm Noncommercial 1.0.0`）。
2. 在仓库 Settings → Actions → General 开启 Read and write permissions 与允许创建 PR。
3. 参照 `examples/minimal_demo/project.yaml` 在根目录创建 `project.yaml`，配置 `name`、`naming_style: strict_underscore`、`forbidden_names`、`placeholders`。
4. 在 `entities/` 下建立五域实体与 `base.yaml`（敏感段落放同目录 `nsfw.yaml`）。
5. 在 `branches/` 下建立 `main.yaml` 与按需的 `main-nsfw.yaml`。
6. 运行验收命令：
   - `python3 -m tavern_cli check .`
   - `python3 -m tavern_cli docs-gen .`
   - `python3 -m tavern_cli build . --branch main`
   - `python3 -m tavern_cli bundle . --branch main --tavern-sync ./tavern_sync.mjs`
7. 提交后由 `.github/workflows/bundle.yaml`、`matrix_ci.yaml`、`sync_template.yaml` 自动负责打包、门禁与上游同步。
