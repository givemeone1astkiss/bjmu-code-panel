---
name: coding-panel
description: 在 Coding Panel 中筛选、挂载和监视已确认的长周期计算与传输，维护 Task 运行日志和 Project 决策记录。查找并复用共享模型和数据集，用户确认后才持久化和登记。仅按用户明确要求在 Doc 撰写或修改文档。短期测试和简单任务不纳入监督。
---

# Coding Panel Skill

## 任务挂载

**只挂载已确认的长周期任务。** 由 Agent 逐项判断并登记。Resources 中出现作业或进程，不会在 Worktop 创建任务。

### 哪些任务需要挂载

| 处理方式 | 判断依据 |
| --- | --- |
| 挂载并跟踪 | 用户已确定要执行、需要持续检查或跨会话接手的正式长程任务。例如完整训练、大批量评测、全量预处理和长时间传输。 |
| 不挂载 | 短期测试、试跑、少量样本验证、环境检查、简单脚本、日常编辑和问答。即使用了 GPU 或提交了 Slurm 作业，也不为这些任务建档或安排巡检。 |
| 重新判断 | 试跑转为正式长程运行时，从确认转为正式任务起跟踪。沿用同一次运行就接管原进程，另起作业则按新作业号登记。 |

用户已确认正式长程运行时无需重复询问。用途不明时先核实任务范围，不单凭运行时长或排队时间决定。登记本身不授权执行、重提、终止作业或修改远端文件。

### 怎么挂载

1. 在 Windows PowerShell 将 `$panelRoot` 设为含 `panel.py` 的仓库根目录。随附版从 `agent-skill/coding-panel/` 向上两级即可定位。首次使用按 [README](../../README.md) 完成初始化。保留任务工作目录，用绝对路径调用 CLI。
2. 查项目和任务。按项目、设备、作业号或进程身份查重。已有记录用 `show TASK_ID` 核对，同一次运行沿用原 ID。独立重跑另建记录，保留历史和归档状态。
3. 确认实际作业号或主进程后立即登记。首次挂载会创建项目和任务目录。保存返回的 `id`、`archive`、`log` 和 `progress`，后续更新使用同一 ID。

```powershell
$panel = Join-Path $panelRoot 'panel.py'
python -B $panel agent projects
python -B $panel agent list
# 需要在线监控且服务未启动时执行
python -B $panel start
```

| 登记项 | 填写要求 |
| --- | --- |
| 项目与名称 | `--project` 用实际项目名。`--name` 用简短英文任务名，省略项目前缀。 |
| 任务说明 | Agent 主动填写 `--description`。用一两句英文说明目标、处理范围和预期产物。 |
| 设备与身份 | Laptop 用 `local` 和 WSL 主进程 PID。SSH 用 `ssh.servers` 的具体主机键和远端 PID。BJMU HPC 用 `bjmu`、`--slurm` 和 `--ref 作业号`。 |
| 计算资源 | CPU 只填 `--type CPU`。GPU 填 `--type GPU`、`--gpu-model`、`--gpus`。型号和卡数以实际分配为准。挂载 PID 或 Slurm 作业时若尚未核实，先省略未知项，确认后补齐。 |
| 状态与位置 | 排队填 `queued`，已运行填 `running`。记录程序日志和输出所在的设备与路径。申请卡数不等于实际占用，排队时间不计入计算用时。 |

下列示例中的项目、编号、路径和指标均为示意，请按实际运行替换。默认启用 Laptop 和 BJMU HPC。仅在用户配置了 SSH 主机时才使用 SSH 示例，将 `SSH_ID` 替换为 `ssh.servers` 中对应的键。WSL 和 SSH 挂载前核对进程启动时间、工作目录及输出，避免把共享账号下的其他任务挂进来。Slurm 提交后直接记录返回的作业号，同一编号复用 `slurm-作业号`。

```powershell
python -B $panel agent register --project "Study" --name "Preprocess full dataset" --description "Tokenize the full corpus and save all shards." --platform local --type CPU --watch-pid 12345 --status running --note "WSL /runs/prep/train.log and /runs/prep/shards/"
python -B $panel agent register --project "Study" --name "Train baseline" --description "Train for 20 epochs and save validation checkpoints." --platform SSH_ID --type GPU --gpu-model A100 --gpus 2 --watch-pid 23456 --status running --note "SSH_ID /runs/base/train.log and /runs/base/checkpoints/"
python -B $panel agent register --project "Study" --name "Evaluate all folds" --description "Evaluate all folds and export per-sample scores." --platform bjmu --slurm --ref 34567 --status queued --note "BJMU HPC /lustre1/study/eval/"
```

本地长程命令也可由 Agent 选择用 `run` 包装启动，避免再用 PID 重复挂载。后台运行在 `--` 前加 `--detach`，让程序自行保存输出。多台机器合作时每次独立运行各有档案，需要合并展示再用 `report`。修改汇报复用同一汇报 ID，`ungroup` 保留成员。

```powershell
python -B $panel agent reports
python -B $panel agent report --id batch-check --name "Batch validation" --description "Validate both batches." --members TASK_A TASK_B
```

## 任务监视

**Task 记录运行到哪一步，Project 记录结果会怎样影响下次决策。** 两级日志都要能追溯到实际任务。它们不触发 Doc 写作。

### 每次检查

检查任务身份和调度状态，再读程序日志、检查点及实际输出。对比上次记录，确认有无进展、异常或资源变化。按约定频率跟踪长程任务，遇到状态变化及时记录。网页刷新和采集器在线不能代替对结果的检查。

| 记录 | 写入时机与内容 |
| --- | --- |
| 程序日志 | 运行时保存标准输出、错误和关键指标。大文件留在计算设备，档案只记路径、必要证据和检查点。 |
| Task 日志 | 用 `update` 记录本次检查的状态、阶段、实测进度、异常、采取的措施和输出位置。确认仍在运行且阶段无变化时可用 `heartbeat` 更新心跳与估时。 |
| Project 日志 | 系统会追加任务变化。Agent 另用 `log --project` 写有复用价值的结论，注明任务 ID、关键证据、适用条件、建议和待验证项。避免逐条转抄进度。没有依据时不编造结论。 |

**同一次训练的两种写法（示例）**

- **Task**　已完成 20 轮，20 个检查点均可读取。第 18 轮验证损失 0.210，第 20 轮为 0.226，评测文件已校验。
- **Project**　任务 `train-01` 在相同验证集上的最低损失出现在第 18 轮。下一次对比使用验证损失最低的检查点，保留第 20 轮作对照。单次结果不足以把 18 轮设为所有实验的停止条件。

默认任务日志在 `projects/<项目名>/tasks/<任务ID>/events.jsonl`，项目日志在 `projects/<项目名>/events.jsonl`。按 `config.json` 的 `logs` 和 CLI 返回路径读写。日志不包含凭据、敏感样本和完整命令行。

### 开始与完成时间

ETD / ATD 显示预计或实际开始时间，ETA / ATA 显示预计或实际结束时间。排队任务优先使用调度器的预计开始时间。手动维护的排队任务只有在有可靠依据时才用 `--etd` 填写带时区的 ISO 时间，失效时用 `--etd unknown`。接管正在运行的任务时优先核实 Slurm 或进程启动时间，必要时用 `--started` 填入真实开始时刻。不要把提交、挂载或检查时间当成开始时间。

每次实际检查都重新评估 ETA。用近期稳定速度计算剩余秒数，即剩余工作量除以每秒处理量，再计入已知的收尾耗时。提交 `--remaining-s` 或带时区的 `--eta`。排队时不预测，速度失效或无法估计时用 `--eta unknown` 清除过期估计。

只有可计量时才填 `--current`、`--total`、`--unit` 和 `--rate-per-s`。Worktop 和 Details 共用时间进度条，按实际开始时间、当前时间和预计完成时间计算。完成后显示 100%。工作量和速率用于日志与估时。不要用阶段数、GPU 利用率或作业时限代替进度。程序可原子更新返回的本机 `progress` 文件。远端无法写入时，由 Agent 核对远端日志后在本机更新。

```powershell
python -B $panel agent update TASK_ID --stage "Validating" --current 120 --total 500 --unit samples --remaining-s 190 --note "120 predictions verified."
python -B $panel agent heartbeat TASK_ID --remaining-s 110
python -B $panel agent update TASK_ID --note "Input speed is unstable." --eta unknown
python -B $panel agent show TASK_ID
```

### 结束与验收

1. 检查退出码或 Slurm 终态，再核对产物数量、完整性和关键指标。进程消失、作业离队或连接断开时先查证，无法确认就保留待核实状态。
2. 手动管理的任务验收通过才标记 `done`。确认失败用 `failed` 并写明原因，确认取消用 `cancelled`。已登记的 Slurm 任务由调度器同步状态。调度器或包装器已写入终态时用 `--note` 追加验收结果，明确任何缺失产物。
3. 用 `show` 复核最终记录。提炼有决策价值的结果写入 Project，在对话中简报结果、产物路径和遗留问题。保留档案和日志，不自行归档、删除或重提。

```powershell
# 手动管理的任务验收通过后
python -B $panel agent update TASK_ID --status done --note "All 20 checkpoints and validation metrics verified."
# 已有终态时只补验收备注
python -B $panel agent update TASK_ID --note "All 20 checkpoints readable. Validation loss 0.210 at epoch 18 and 0.226 at epoch 20."
# 有可复用结论时写项目日志
python -B $panel agent log --project "Study" --note "train-01: epoch 18 minimized validation loss (0.210 vs 0.226 at epoch 20). Compare best checkpoints on the same split. Retest before changing the stopping rule."
```

## 持久资产的复用与维护

**先查 Assets，再决定是否下载。** 用户同意在本次任务中使用某项资产，不等于同意长期保存或登记它。

### 查找与复用顺序

1. 在 Datasets 或 Models 按名称、版本、用途搜索。核对预处理、格式、许可证或访问权限、完整性及路径可用性。Assets 只登记描述和位置，实际内容要到存储端核实。
2. 优先就地复用当前机器已有副本和已挂载的共享目录。需要复制时，先找邻近机器上的兼容副本，检查容量、权限和连通性，优先设备间直接复制并校验结果。
3. 没有可复用的副本时，按本次任务授权下载或制作，先在任务工作区使用。不要覆盖既有版本或自行移入长期共享目录。

```powershell
python -B $panel agent assets "Study" --kind dataset
python -B $panel agent assets "Encoder" --kind model
```

### 用户确认后再持久化

向用户说明名称与版本、用途、来源、大小、目标设备和目录，明确询问是否长期保存并登记到 Assets。用户已明确同意相同范围时沿用该确认。未获确认时保留当前工作副本，不写入 Assets，不自行清理。为已登记资产添加新位置也须获得确认。

确认后保存并验证资产。登记准确描述和位置。相同版本且内容等价的副本沿用原 ID 追加位置，存在影响使用的差异时另用 ID 和名称。回查位置及可读性。临时数据和一次性中间产物不登记。

```powershell
# 仅在用户确认、持久化完成且内容已验证后执行
python -B $panel agent asset-add --kind dataset --id study-v1 --name "Study v1" --description "Tokenized evaluation splits, v1." --platform local --path /data/study-v1
# 新位置也须获得确认
python -B $panel agent asset-add --id study-v1 --platform SSH_ID --path /data/study-v1
python -B $panel agent assets study-v1
```

## 文档撰写与交付

**仅在用户明确要求新建或修改文档时动笔。** 计划、内容和更新范围由用户提出。日常问答、讨论大纲、进度汇报和验收结论直接在对话中处理。任务完成、日志更新或资产入库都不触发写文档。

### 位置与组织

所有面向用户的文档统一放在 Panel 的 Doc 中。先查 `docs`，同一篇原地更新。新文档使用 `doc-init` 创建，独占 `projects/<项目名>/doc/<文档标题>/`，入口为 `index.html`。目录名、`<title>` 和主标题一致。已归档项目在 Doc 中隐藏，不自行解档或改投其他项目。

```powershell
python -B $panel agent docs
# 仅在用户明确委托且文档尚不存在时执行
python -B $panel agent doc-init --project "Study" --title "Validation Results"
```

### 可用形式与格式

| 形式 | 适用内容与实现 |
| --- | --- |
| 静态 HTML | 方案、实验报告、方法说明和操作规范。用标题、段落、列表、表格、代码块和折叠附录组织。 |
| 图文与对比 | 在 `images/` 存放 PNG、JPEG、SVG、WebP、AVIF 或 GIF。图片有替代文字，图表标注单位、图例、数据来源和对照条件。 |
| 交互式 HTML | 用本篇 `style.css`、`script.js`、`libs/` 制作交互图表、筛选、排序和参数对比。`data/` 可放 JSON 或 CSV。模板 `readData` 对 JSON 返回解析结果，对 CSV 返回文本。 |

### 撰写与验收规范

使用 `doc-init` 生成的模板。仓库中的[文档模板](../../src/bjmu_code_panel/templates/document/)提供 HTML、样式和本地数据读取示例。按用户给定的大纲组织正文。实验报告交代问题、结论、任务 ID、版本、关键证据和局限。正文应能独立阅读，交互图提供数值表或文字结论。示例数据明确标注。

所有资源使用本篇相对路径，不访问面板接口、外部服务或其他项目文件。保留模板明暗主题锚点。在 Doc 内检查标题、数值、图片、键盘操作、缺失数据提示、窄屏及两种主题。验收后记录文档位置，在对话中提供 Doc 入口和项目内标题，不另发目录外的文档副本。
