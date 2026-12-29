# RFC: 外部工具底座、仓群全白名单与三端同步防覆盖

- **Status**: Accepted（2026-12-29 本机验收落地，待远端提交推送）
- **Scope**: `tavern_cli/{workspace,skills,sync,cli}.py`、`workspace.yaml`、主机仓群白名单 `[[maintained_repos]]`

## 1. 背景与问题

1. 工具底座 fork 与第三方上游技能仓曾误置于作品工作区内部，且 `workspace-doctor` 仅扫 `workspace.yaml` 已声明节点内部，漏检工作区全域未登记 `.git` 与顶层野目录。
2. `tavern-cli drive pull` 原先直接 `rclone copy` 覆盖工作区；`sync_all()` 与 `drive push` 虽保存 `sync_state.json`，却未在推送前对比远端变更，存在覆盖移动端改动的风险。
3. 门禁层缺少全白名单准入控制（依赖黑名单正则会漏放任意改名目录，硬编码账号名违反配置外置铁律）。

## 2. 设计方案

1. **三层物理隔离**：
   - 工具底座 fork 与第三方只读上游技能仓均置于作品工作区外部，通过 `workspace.yaml` 的 `tool_root` 与 `skills_sources[].path` 外指引用。
   - 作品工作区根无 `.git`，仅放薄实例、登记表与纯文本作品资产；`Assets/` 与 `Derived/` 保持物理隔离且不入 Git、不入自动 Drive 同步。
2. **单一机器可读白名单真源（零硬编码账号名）**：
   - 复用主机台账 `[[maintained_repos]]`（字段：`id`、`path`、`remote`、`upstream`、`branch`、`category`、`push_allowed`、`role`、`status`）。
   - 执行层 `PreToolUse` 门禁与 `tavern-cli workspace doctor` 均动态读取该真源与 `workspace.yaml`，缺失/解析失败/未登记/远端不符/越权推送一律 fail-closed 阻断。
3. **三端同步安全闭环**：
   - `sync_state.json` 同时落盘 `sha256`、`md5`、`size`。
   - 推送前经单次 `rclone lsjson --recursive --fast-list --hash` 执行三方 MD5/size 比对；发现远端修改、双方冲突或远端枚举失败即中止。
   - `drive pull` 固定拉入 `Derived/_workspace/drive_pull_YYYY-MM-DD/` 并生成 `_pull_report.json`，严禁直接覆盖工作区或 `main`。

## 3. 风险与未覆盖边界

- 存量重复仓（`ST-Vertex-PayGo` 双份、`lawnchair-layout-editor` 嵌套工作副本）与含 `upstream` 却位于自研目录的存量仓已在对账报告标注 `status`，未经授权不擅动。
- 无 Git 节点（`gbu_shared`、`gbc`、`k_on`）及工作区顶层配置尚无独立 Git 历史，仍仅依赖 Drive 单向镜像备份。
- `drive pull` 自动创建临时分支 `drive-YYYYMMDD` worktree 合入流程尚未自动化，当前采用安全隔离落盘 + `_pull_report.json` 报告。
