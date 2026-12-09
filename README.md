# ACE Kit

ACE Kit 0.1.0-alpha.1 把工程判断做成六个按需调用的 Agent Skill。Lite 模式由用户点名调用各项工作流。Adaptive 模式允许宿主按上下文启用策略选择。

| Skill | 用途 |
| --- | --- |
| `ace-strategy` | 根据投入、风险和证据选择下一步 |
| `ace-evidence` | 用可运行检查或原始产物核对验收条件 |
| `ace-phase-gate` | 管理多阶段工程的进入和退出条件 |
| `ace-review` | 独立复验证据并审查重要主张 |
| `ace-failure` | 区分失败、未知和已提交状态，处理恢复 |
| `ace-distill` | 把经过复验的经验整理成限定适用范围的方法 |

## 安装

在仓库目录运行以下命令。目标必须是一个已有项目。Windows PowerShell 和 macOS 提供不依赖 Python 的安装器。

```powershell
.\prototype\Install-ACE.ps1 -Project 'C:\path\to\your-project'
```

```sh
/bin/sh ./prototype/install-ace.sh --project /path/to/your-project
```

也可以用 Python 3.10+ 安装、切换模式和卸载。下列命令只管理指定项目中的 ACE 技能。

```sh
python prototype/ace.py install --project /path/to/your-project
python prototype/ace.py status --project /path/to/your-project
python prototype/ace.py set-mode --project /path/to/your-project --mode adaptive
python prototype/ace.py uninstall --project /path/to/your-project
```

在目标项目新开聊天，输入 `$ace-evidence 核对这个改动是否满足三个验收条件`。已有本地插件市场工作流的用户可以使用 [插件清单](prototype/plugins/ace-kit/plugin.json) 和[市场入口](prototype/.agents/plugins/marketplace.json)。

## 复验

```sh
python evaluations/development_tasks.py negative-controls
python evaluations/verify_offline.py
```

第二项检查使用本机 Codex CLI 和脚本驱动的回环服务，覆盖技能发现、策略选择、插件安装与卸载。它在临时目录运行。用于评估的合成任务及评分脚本在 [phase1/bench](phase1/bench/)。

要建立自己的三组对照，使用 Python 3.11+ 和本机 Codex CLI。Windows 上请选择 Codex 沙箱可执行的 Python 安装，用户配置目录里的虚拟环境启动器可能受限。执行 `python phase1/bench/prepare.py freeze`，再执行 `python phase1/bench/prepare.py verify`。它会冻结本次运行的 CLI 摘要、这些公开技能及十个任务。可用 `python phase1/bench/dry_run.py --all-tasks --report phase1/ACE_PHASE1_RAW_RESULTS.json` 跑十道合成题。自己的 `phase1/freeze/` 和运行产物由 Git 忽略。离线试验检验流程与计量，真实模型效果需要单独测量。

源码按 [MIT 许可证](LICENSE)发布。
