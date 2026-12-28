# 长期维护手册

## 一、文档分层与防漂移

- **工程与 AI 规范真源**：[.trellis/spec/index.md](../.trellis/spec/index.md)（每次改动架构、Schema、命名或同步规则必须同笔更新）。
- **面向人类的长期文档**：`docs/`（仅描述当前态，不堆历史流水账）。
- **自动生成文档**：`docs/entities_and_branches.md` 始终由 `tavern-cli docs-gen` 生成，CI 执行 `--check` 阻断漂移。

## 二、日常升级 StageDog 上游

1. GitHub Actions `.github/workflows/sync_template.yaml` 每日自动检查 `StageDog/tavern_helper_template` 并创建 PR。
2. 人工只需核对 `.github/.templatesyncignore` 是否完整覆盖自有目录，并确认 `bundle` 与 `ci` 两个工作流全绿。
3. 需本地手动拉取上游时执行：
   ```bash
   git fetch upstream main
   git merge --no-edit upstream/main
   ```
4. 确认 `package.json` / `webpack.config.ts` / `tavern_sync.mjs` 与 `tavern-cli` 接口无冲突后推送。

## 三、变更检查清单

1. `python3 -m tavern_cli check <project>` 通过（含原子键、下划线命名、禁名、宏卫生、隔离断言）。
2. `python3 -m tavern_cli docs-gen <project> --check` 通过。
3. `pnpm build`（若改动前端或脚本）与 `matrix_ci.yaml` 全绿。
4. 若新增自定义目录或配置文件，同步登记至 `.github/.templatesyncignore` 与 `.trellis/spec/stagedog_upstream.md`。
