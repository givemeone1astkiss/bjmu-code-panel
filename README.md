# BJMU Code Panel

在 Windows 上运行的本地计算面板，用浏览器查看 **BJMU HPC** 和 **Laptop（WSL）** 的实时状态。面板只监听本机回环地址，数据保存在本地。首次启动没有项目、任务、文档、数据集、模型或 SSH 主机。

| 页面 | 功能 |
| --- | --- |
| Resources | 按分区查看 Slurm 节点、显卡、占用用户、作业用时和 Lustre 配额。Laptop 展示 WSL 内的资源和计算进程。 |
| Worktop | 按项目跟踪由 Agent 明确登记的任务，查看进度、预计完成时间、实际结束时间和运行日志。 |
| Assets | 查询和维护可复用的模型与数据集位置。 |
| Doc | 阅读项目下的 HTML 文档，支持本地图片、图表和交互脚本。 |

## 安装

### 1. 准备 Windows 和 WSL

Windows 端需要 **Python 3.10 或更高版本**、WSL 2 和现代浏览器。默认发行版为 Ubuntu。面板使用 Python 标准库，源代码模式无需安装第三方 Python 包、Node.js 或数据库。

在 PowerShell 中检查环境。

```powershell
python --version
wsl --list --verbose
```

若尚未安装 WSL，在管理员 PowerShell 中运行 `wsl --install -d Ubuntu`，按提示重启并完成 Ubuntu 用户初始化。已安装其他发行版时，可在下一步初始化面板后将 `config.json` 的 `wsl` 改为实际发行版名称。

### 2. 在 WSL 中安装 BJMU 连接工具

BJMU HPC 需要已获授权的集群账号、Windows 端校园 VPN、WSL 中可用的 VPN 路由和 **`bhc` 连接器**。`bhc` 来自单独提供的 `bjmu-hpc` 工具包。仓库不分发连接器、账号、密钥、验证码或 VPN 配置。

在 Ubuntu 终端安装基础依赖。连接器还需要 `gopass` 和适用的 GPG 凭据，请按照所在团队的接入说明完成安装和个人认证配置。

```bash
sudo apt update
sudo apt install -y python3 openssh-client sshpass iproute2 gnupg
```

如果已有可用的 `bhc`，跳过下面的安装命令。否则进入受信任的 `bjmu-hpc` 工具包根目录，确认其中有 `scripts/bjmu_connect.py`，再执行以下命令。

```bash
install -Dm755 scripts/bjmu_connect.py "$HOME/.local/bin/bhc"
export PATH="$HOME/.local/bin:$PATH"
```

连好 VPN 后，在 WSL 中验证连接器。面板会在 WSL 的 `PATH` 和 `~/.local/bin/bhc` 中查找它。

```bash
bhc check
bhc vpn-status
bhc ssh -N 1
```

确认 `VPN ready: yes` 且能进入首个登录节点后，退出手动会话。面板会自行建立只读采集会话。集群端使用 Python 3、`scontrol`、`squeue` 和 `sacct`。显卡与配额明细分别取决于 `gpuinfo` 和 `lfs quota` 的可用性。WSL 的 GPU 数据依赖 `nvidia-smi`。

若暂时只使用 Laptop，可在本地配置中将 `bjmu.enabled` 设为 `false`，跳过 VPN 和 `bhc` 的配置。

### 3. 初始化面板

将仓库克隆到 Windows 本地目录。在包含 `panel.py` 的仓库根目录打开 PowerShell。

```powershell
python panel.py init
python panel.py check
```

`init` 从[默认模板](src/bjmu_code_panel/defaults/config.example.json)生成根目录的 `config.json`，已有文件会保留。`check` 校验配置，检查 WSL 能否找到 Python 和已启用的连接器。集群登录和 VPN 状态仍需通过 `bhc` 检查。

## 启动与停止

```powershell
python panel.py open
```

这会在后台启动服务并打开 [Resources](http://127.0.0.1:8765/#resources)。首次采集可能需要等待一个周期。浏览器可以随时关闭，后台服务会继续运行。

| PowerShell 命令 | 用途 |
| --- | --- |
| `python panel.py start` | 后台启动，不打开浏览器 |
| `python panel.py status` | 查看本目录的服务状态和访问地址 |
| `python panel.py open` | 启动服务或打开已有实例 |
| `python panel.py stop` | 停止当前面板，不终止计算作业 |
| `python panel.py serve` | 前台运行以排查启动问题 |
| `python panel.py agent --help` | 查看任务、项目日志、资产和文档命令 |

**默认端口为 8765。** 如果另一份面板已经占用它，请在新副本的 `config.json` 中选用其他空闲端口，再启动新副本。修改运行中实例的端口、WSL 发行版或日志路径前，先用原配置停止服务。后台启动日志默认为 `data/service.log`。

## 数据和配置

- `config.json` 支持 `#` 注释。网页和 Laptop 默认每 5 秒更新，集群采样周期为 60 秒，登录节点巡检周期为 300 秒。
- 默认只显示 BJMU HPC 和 Laptop。可选 SSH 主机通过本机 `ssh.servers` 配置。每台主机使用独立名称和 `address`、`port`、`user` 字段。该功能使用 Windows OpenSSH，忽略 SSH 配置文件，保留密钥认证和主机校验。
- Resources 只读采样不会自动创建任务。Agent 按需使用 `python panel.py agent register --help` 查看挂载参数，使用 `python panel.py agent list` 查看已挂载任务。已登记的 Slurm 作业按作业号同步状态。
- `config.json`、`projects/`、`data/`、日志和运行时生成的网页均由 Git 忽略。请勿将采集结果、凭据或个人目录提交到仓库。

## 目录结构

```text
bjmu-code-panel/
├── panel.py                         # 源码启动入口
├── pyproject.toml                   # Python 包和工具配置
├── src/bjmu_code_panel/
│   ├── cli.py、runtime.py           # 命令入口与后台进程
│   ├── server.py、build.py          # 本地 HTTP 服务与前端构建
│   ├── configuration.py、panel_paths.py
│   ├── defaults/config.example.json # 可分发的默认设置
│   ├── collect.py、probes/          # 采集调度和各平台探针
│   ├── agent.py、records.py、reporting.py
│   ├── assets.py、asset_config.py   # 资产目录
│   ├── documents.py、templates/     # 文档阅读与模板
│   └── web/                         # HTML、CSS、JavaScript 和字体
├── tests/                           # 隔离测试
├── config.json                      # 本地生成
├── projects/                        # 本地项目、任务、日志和文档
└── data/                            # 本地状态、资源缓存和前端产物
```

## 开发与验证

```powershell
python -m unittest discover -s tests -v
```

测试在临时目录中运行，不需要真实集群或现有任务。前端源码在 `web/`，启动时自动构建。修改前端后重启服务，再刷新浏览器。

也可以在虚拟环境中执行 `python -m pip install .`，之后通过 `bjmu-code-panel` 调用同一套命令。源码入口使用仓库根目录保存本地状态。安装版默认使用当前工作目录，可通过 `CODING_PANEL_HOME` 指向固定的本地目录。

内置 Inter 字体随附 [SIL Open Font License](src/bjmu_code_panel/web/fonts/OFL.txt)。
