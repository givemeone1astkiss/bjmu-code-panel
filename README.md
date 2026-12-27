<h1 align="center">BJMU Code Panel</h1>

<p align="center">
  <strong>在一个浏览器窗口里查看 BJMU HPC、SSH 服务器和 WSL，按项目跟踪长周期计算任务。</strong>
</p>

<p align="center">
  <a href="#快速开始">快速开始</a> ·
  <a href="#平台接入">平台接入</a> ·
  <a href="#运行截图">运行截图</a> ·
  <a href="#命令行">命令行</a> ·
  <a href="agent-skill/coding-panel/SKILL.md">Agent Skill</a> ·
  <a href="#开发">开发</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/worktop-dark.png">
  <img src="docs/images/worktop.png" width="100%" alt="Worktop 按项目列出分布在集群、SSH 服务器与本机的任务，展示运行状态、时间进度和完成时间">
</picture>

<p align="center"><sub>Worktop · 运行中的任务显示预计完成时间，结束后显示实际完成时间。所有截图均来自使用示例数据的独立实例。</sub></p>

一次实验可以在 WSL 预处理数据，在集群训练，再到 SSH 服务器评测。**Resources** 展示每台设备的占用情况，**Worktop** 把分散的任务放回同一个项目。Agent 可以从命令行读取同一份资源快照，按项目接续上次的运行记录。

## 快速开始

在 **Windows** 上运行，准备好 **Python 3.10+**、**WSL 2** 和现代浏览器。WSL 发行版需要提供 `python3`，默认使用 Ubuntu。源码运行只用 Python 标准库。

在 PowerShell 中克隆仓库并生成本地配置。

```powershell
git clone https://github.com/givemeone1astkiss/bjmu-code-panel.git
cd bjmu-code-panel
python panel.py init
```

**首次启动前选择平台。** 已配置 [BJMU HPC Connector](https://github.com/givemeone1astkiss/bjmu-hpc-connector) 和 VPN 时，可保留默认设置。只用 Laptop 或 SSH 时，打开仓库根目录的 `config.json`，把已有的 `bjmu.enabled` 改为 `false`。

```json
{
  "bjmu": {
    "enabled": false
  }
}
```

保留配置文件中的其他字段，然后检查环境并启动服务。

```powershell
python panel.py check
python panel.py open
```

浏览器会打开 [Resources](http://127.0.0.1:8765/#resources)。等到 Laptop 显示 **Online** 后即可查看 WSL 读数。首次启动时 Worktop 为空，资源采样不会自动登记任务。

| 管理服务 | PowerShell |
| --- | --- |
| 后台启动，不打开浏览器 | `python panel.py start` |
| 查看运行状态与访问地址 | `python panel.py status` |
| 停止面板，保留运行中的计算任务 | `python panel.py stop` |
| 前台运行以排查问题 | `python panel.py serve` |

## 平台接入

| 平台 | 数据来源 | 默认采样间隔 |
| --- | --- | --- |
| Laptop | 指定 WSL 发行版中的计算进程、CPU、内存和磁盘，GPU 读数来自 `nvidia-smi` | 5 秒 |
| BJMU HPC | WSL 中的 BHC 会话、Slurm、GPU 遥测和 Lustre 配额 | 集群 60 秒，登录节点巡检 300 秒 |
| SSH Server | Windows OpenSSH 和远端 Linux 主机上的 Python 3 | 每台 20 秒，默认未配置主机 |

网页默认每 5 秒读取本地快照。判断机器是否空闲时，请查看对应资源的 **Updated** 时间。点击右上角刷新按钮还会让正在等待重试的采集器提前重连。在线或正在采集的平台保持原有进度。连续点击会合并，关闭网页自动刷新时也会短暂跟进本次结果。

服务约每 2 秒检查一次 Windows 网络状态和 IPv4 路由。检测到网络恢复或 VPN 路由变化时，会唤醒正在等待重试的远程采集器。网络状态和路由均未变化时，仍按计划重试。服务不会修改路由或启动 VPN。

### BJMU HPC

`bjmu.enabled` 是全局开关，默认 `true`。设为 `false` 或 `"disabled"` 后，面板停止 BHC 采集，并隐藏集群入口、任务和资产中的集群路径。已有档案留在本地，重新启用后可见。修改开关无需重启服务。

面板使用两条独立的 BHC 会话。第一条固定在 `bjmu.loginNodes` 的首个节点上查询 Slurm。第二条延后 30 秒启动，按 `bjmu.intervalSeconds` 采集首个登录节点及 Lustre 配额，按 `bjmu.loginScanSeconds` 巡检其余节点。登录节点切换失败时，Slurm 仍会按原周期更新。

Slurm 首次采集失败时显示 **Retrying**，保留上次读数，并从 Agent 的可用资源列表中排除过期数据。连续两次失败才显示 **Offline**。两条 BHC 会话失败后依次等待 20、40、60 秒，后续等待上限为 60 秒，成功后恢复正常周期。登录、节点切换和查询耗时另计。资源页和服务日志（默认 `data/service.log`）会标出出错节点和采集阶段。

<details>
<summary><strong>配置 BHC 与验证集群连接</strong></summary>

使用已获授权的集群账号。在 Windows 上连接校园 VPN，在面板指定的 WSL 发行版中安装 [BHC](https://github.com/givemeone1astkiss/bjmu-hpc-connector#readme)。连接器需要 Python 3.10+、OpenSSH、`sshpass`、GnuPG、`gopass` 和 `pipx`。按照连接器仓库的说明完成认证和 VPN 路由设置，在 WSL 内验证连接。

```bash
bhc check
bhc vpn-status
bhc ssh -N 1
```

确认 `VPN ready: yes`，并能登录 `login01`，然后输入 `exit` 退出验证会话。面板从 WSL 的 `PATH` 或 `~/.local/bin/bhc` 查找连接器。`python panel.py check` 仅检查本地配置和命令是否可用，实际登录需单独验证。

集群端需要 Python 3 和 Slurm 工具。逐卡数据和 Lustre 配额分别依赖集群提供的 `gpuinfo` 与 `lfs quota`。

</details>

<details>
<summary><strong>添加 SSH 服务器</strong></summary>

在 Windows 上先核对远端主机指纹，确认 OpenSSH 能以密钥方式无交互登录。在 `config.json` 顶层加入 `ssh`，替换示例中的主机名、端口和用户名。

```json
{
  "ssh": {
    "servers": {
      "Atlas": {
        "address": "gpu.example.org",
        "port": 22,
        "user": "researcher",
        "hourlyRate": 0,
        "note": "Training"
      }
    }
  }
}
```

`Atlas` 同时是面板中的主机标识和 CLI 的 `--platform` 参数。`note` 可省略。面板跳过 `~/.ssh/config`，保留 OpenSSH 的密钥认证和主机校验。不要在配置中写入密码、私钥或验证码。

</details>

<details>
<summary><strong>配置 WSL 或只监控本机</strong></summary>

用 `wsl --list --verbose` 核对发行版名称与版本。尚未安装时，可在管理员 PowerShell 中执行 `wsl --install -d Ubuntu`，按提示完成系统重启和用户初始化。使用其他发行版时，将 `config.json` 的 `wsl` 设置为对应名称。

Laptop 采集指定发行版内的计算进程。需要 GPU 指标时，先在该发行版中检查 `nvidia-smi`。只监控本机时关闭 `bjmu.enabled`，不添加 SSH 主机。

</details>

## 运行截图

点击缩略图查看原图。

| **BJMU HPC** · 按分区查看 GPU 分配、节点与存储配额 | **SSH Server** · 查看各台主机的负载、逐卡进程和显存 |
| :--- | :--- |
| [![BJMU HPC 的 Lustre 用量、分区列表及节点逐卡详情](docs/images/cluster.png)](docs/images/cluster.png) | [![SSH 主机汇总与单机 GPU 利用率、用户、任务和用时](docs/images/servers.png)](docs/images/servers.png) |
| **Assets** · 同一数据集或模型的多个存储位置 | **Doc** · 按项目阅读带图表的 HTML 报告 |
| [![数据集在三台设备上的存储路径](docs/images/assets.png)](docs/images/assets.png) | [![项目目录及带有模型误差对比图的示例文档](docs/images/doc.png)](docs/images/doc.png) |

## 命令行

以下命令在仓库根目录执行，查询结果以 JSON 返回。运行 `python panel.py agent --help` 可查看全部子命令。已配置 `panel` 快捷命令的用户可用它替换 `python panel.py`，源码安装无需设置别名。

### 选择计算设备

```powershell
python panel.py agent resources
python panel.py agent resources --platform bjmu --type CPU
python panel.py agent resources --platform ssh --model A100 --min-gpus 2
python panel.py agent resources --platform local --all
```

第三条命令查找**单机至少有两张空闲 A100 的候选服务器**。查询读取面板最近一次采样，不会新建 SSH 连接或预订显卡。先检查 `sources` 中的连接状态和采样时间。浅绿色短柱表示采样时未发现占用，提交前仍需核对权限、资源占用和调度限制。

### 接手一个项目

```powershell
python panel.py agent projects --names-only
python panel.py agent list --project "GraphFold" --active
python panel.py agent list --project "GraphFold" --stale
python panel.py agent show TASK_ID --project "GraphFold"
```

将 `GraphFold` 换成实际项目名，`TASK_ID` 换成列表返回的 `id`。`--active` 排除归档项目和任务，包含未归档的已完成任务。`--stale` 列出心跳过期、需要复核的任务。查询不会刷新心跳。查重时去掉 `--active` 即可包含归档记录。

### 跟踪已提交的作业

以下示例会**写入本地档案**。仅在作业已提交、确认尚未登记后运行，用实际 Slurm 作业号替换 `JOB_ID`。

```powershell
python panel.py agent register --project "GraphFold" --name "Train graph encoder" --description "Train the encoder and save the best validation checkpoint." --platform bjmu --slurm --ref JOB_ID --status queued --partition gpu_l48 --gpus 2 --estimated-hours 1.5
```

`register` 关联已有作业，`run` 会启动新命令并登记。已登记的 Slurm 作业随采样同步状态。Worktop 依据实际开始时间和预计完成时间估算进度。没有可靠估时的任务显示 `—`。

### 原对话定时复核

将 [Coding Panel Skill](agent-skill/coding-panel/SKILL.md) 安装到负责计算的 Codex 环境。保持 Panel 服务运行，确保本机 Codex CLI 支持 [codex queue](https://learn.chatgpt.com/docs/cli/reference)。对于由 Codex 登记的正式长程任务，Panel 从调用环境取得会话 ID，每个新 Task 都有自己的定时记录。无需配置云端计划。

- Windows 使用 PATH 中的 `codex.exe`。WSL 使用桌面应用配套的 Codex CLI，找不到时尝试用户级 CLI 或系统命令。原对话与 Panel 必须使用同一用户及对应的 Codex 环境。
- WSL 中请在 Windows 文件系统上的仓库根目录调用 `python3 bin/panel agent ...`。此入口需要 WSL 互操作和可用的 Windows `python.exe`，会把原对话 ID 和发行版名称传给 Windows 后端。发行版应与 `config.json` 的 `wsl` 一致。
- 在没有会话 ID 的终端中登记，或在 `register`、`run` 时加入 `--no-review`，仅保存任务。旧计划不会自动迁移。

Panel 约每 5 秒检查一次。排队时跟随 ETD，开工后跟随 ETA，暂时无法估时则默认 15 分钟后复查。任务提前结束且仍待验收时，默认留出 60 秒给当前 Agent 回写结果。取消或归档会停止后续投递。

```powershell
python panel.py agent review status TASK_ID
python panel.py agent review due --project "GraphFold"
python panel.py agent review claim TASK_ID --ticket TICKET
# 实查设备、更新任务与日志，回读后再确认
python panel.py agent review complete TASK_ID --ticket TICKET
python panel.py agent review pause TASK_ID
python panel.py agent review schedule TASK_ID --at ISO_TIME
```

`ISO_TIME` 使用带时区的未来时间。改期会使旧票据失效。只有原对话能领取和完成复查，完成前需要本轮新的 Agent 检查备注。未结束的任务会安排下一次检查。

忙碌对话在当前轮结束后处理排队消息，也可通过 `due` 主动查收。已入队的消息保留在原会话。若目标会话已卸载且本地服务无法唤醒它，消息会等到重新加载后处理。`wake_warning` 表示唤醒未获确认。`blocked` 或 `uncertain` 时请先核对队列和执行环境，避免重复投递。只有 `completed` 表示终态已验收。

### 预算和支出

详情的 **Budget / Cost** 在任务结束前显示预算，结束后显示按实际用量估算的支出。上例申请 2 张卡，预计运行 1.5 小时，按每卡时 2.90 元计算，预算为 8.70 元。排队时间不计费。

- 提交或调整总耗时用 `--estimated-hours` 或 `--estimated-s`。运行期间更新 `--eta` 或 `--remaining-s`，预算按已运行时间加预计剩余时间自动重算。Agent 无需填写金额。
- 在 `config.json` 的 `bjmu.partitions` 维护分区单价 `hourlyRate`，`bjmu.nodes` 以真实节点名覆盖。默认采用 [BJMU 校内计费标准](https://ai4dd.bjmu.edu.cn/account-and-policy/billing-policy.html)。GPU 按卡时，CPU 按核时，GPU 作业附带的 CPU 不另计。`debug` 和登录节点默认免费。
- SSH 在 `ssh.servers` 的对应主机内设置 `hourlyRate`，默认 0 元。`billingUnit` 可选 `host`（默认，整机时）、`gpu`（卡时）或 `cpu`（核时）。按卡或核计费时分别填写 `--gpus` 或 `--cpus` 的总量。
- Slurm 优先使用实际分配量和记账秒数。手动结算时用 `--started` 和 `--ended` 提供已核实的起止时间。`agent show` 返回 `budget_cny` 与 `cost_cny`。计费依据不足时显示 `—`，最终账单以平台为准。

### 查看项目日志

在 Worktop 点击项目旁的日志图标。**New** 显示首次挂载的任务，**Check** 显示 Agent 的检查记录，**Result** 显示单次任务的验收结果，**Summary** 显示项目阶段总结和跨任务结论。**All** 合并显示每类最近 40 条。界面操作和自动采样留在原始记录中，不占用展示名额。

首次登记和 Agent 的任务更新会自动归类。单任务补记用 `--task` 关联已有任务并沿用任务名。项目总结用 `--type summary` 直接写正文，无需标题。旧版显示为 `Project summary` 的独立记录在读取时归入 **Summary**，原始日志保持不变。省略类型的新记录默认为 `result`。补记不会改变任务状态。

```powershell
python panel.py agent log --project "GraphFold" --type result --task TASK_ID --note "The smaller model matched baseline accuracy on the validation set."
python panel.py agent log --project "GraphFold" --type summary --note "T1 and T2 both met the validation target. Use the smaller model for the next evaluation."
```

## 本地档案

服务只监听 `127.0.0.1`。默认情况下，配置、运行缓存和项目档案都保存在本机，Git 会忽略它们。备份时请保留 `config.json`、`projects/` 和 `data/`，自定义的日志目录也应一并备份。

```text
bjmu-code-panel/
├── panel.py                      # 源码入口
├── bin/panel                     # WSL 调用 Windows 后端的桥接入口
├── src/bjmu_code_panel/          # 服务、采集器、Web 界面与文档模板
├── agent-skill/coding-panel/     # Agent 工作规范
├── tests/                        # 隔离测试
├── config.json                   # 本机设置与资产目录，支持 # 注释
├── data/                         # 运行日志、资源缓存与合并汇报
└── projects/<project>/
    ├── project.json              # 项目索引
    ├── events.jsonl              # 项目日志
    ├── tasks/<id>/               # task.json、events.jsonl、progress.json、timer.json
    └── doc/<title>/              # index.html、样式、脚本与图片
```

`init` 从[默认模板](src/bjmu_code_panel/defaults/config.example.json)创建配置，已有文件会保留。修改 `port`、`wsl` 或 `logs` 前先停止服务，保存后重新启动。默认服务日志位于 `data/service.log`。

## 开发

```powershell
python -m unittest discover -s tests -v
```

测试使用临时目录和模拟采样，无需集群账号。安装 Node.js 后可一并运行前端逻辑测试。修改 [Web 源码](src/bjmu_code_panel/web) 后，重启服务并刷新页面。

也可在虚拟环境中执行 `python -m pip install .`，使用 `bjmu-code-panel` 命令。安装版默认以当前工作目录为数据根目录。跨项目使用时，将 `CODING_PANEL_HOME` 设为固定目录。

内置 Inter 字体的授权见 [SIL Open Font License](src/bjmu_code_panel/web/fonts/OFL.txt)。
