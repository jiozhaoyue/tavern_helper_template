# 多 Harness 技能统一管理规范（Skills Distribution）

> 状态：正式生效

## 1. 设计原则

- **唯一外部镜像**：外部技能仓库（如 `TavernWeave`）作为工作区外部的独立只读镜像存放在 `skills_sources[].path` 指向的路径（必须位于工作区与工具底座仓外部，并登记于主机仓群白名单 `[[maintained_repos]]`），严禁放入作品工作区或嵌套进 `tavern_helper_template` 内部造成仓套仓。
- **配置驱动零硬编码**：`tavern_cli/skills.py` 完全由工作区 `workspace.yaml` 中的 `skills_sources` 驱动，不硬编码任何仓库名、宿主路径或特定工作区名。
- **项目级隔离、零污染全局规则**：所有技能仅分发到工作区本地点目录或 `$DERIVED` 产物目录，严禁自动修改 `~/.codex/AGENTS.md`、`~/.claude/CLAUDE.md`、`~/.gemini/AGENTS.md` 等全局规则文件。

## 2. 支持的 Target 类型

| `kind` | 默认落点 | 说明 |
| :--- | :--- | :--- |
| `codex_skills` | `.agents/skills` | Codex / 通用 Agent Skills 规范目录 |
| `claude_skills` | `.claude/skills` | Claude Code 项目级技能目录 |
| `opencode_skills` | `.opencode/skills` | OpenCode 项目级技能目录 |
| `antigravity_plugin` | `.agents/plugins/<pkg>` | Antigravity 原生插件目录（含 `rules/AGENTS.md` 与 `agents/*.md`） |
| `dsh_bundle` | `$DERIVED/_workspace/dsh_plugin` | DeepSeek Harness `.tgz` 插件包产物 |

## 3. 统一命令与校验门禁

- `tavern-cli skills update`：对全部 `skills_sources` 执行上游 `git pull --ff-only`，随后自动触发 `sync` 与 `verify`。
- `tavern-cli skills sync`：按配置语言（如 `zh-CN`）全量构建并同步至各目标宿主。
- `tavern-cli skills verify`：逐宿主比对技能数量（如 `24/24`）、语言记录与构建产物一致性，任一偏差非零退出。
