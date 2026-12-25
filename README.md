# opsbox v2.7 — Windows 运维工具箱（图形界面 + 命令行，单文件 exe）

> ## ⚠ 系统要求
> **Windows 10（1809 及以上）或 Windows 11，64 位。不兼容 Windows 7 / 8 / 8.1，也不支持 32 位系统。**
> （打包用的是 Python 3.13，官方已不支持 Win7；另外 Win10 2004 以下没有 `pnputil /enum-devices`，外设页的 USB/蓝牙列表会是空的）

## 截图

| 主页 · 设备体检 | 网络 · 连接信息 |
|:---:|:---:|
| ![主页](docs/screens/01-home.png) | ![连接信息](docs/screens/02-net-info.png) |
| **网络 · 局域网设备**（主机名已改写） | **网络 · 外设 / ADB / 串口（USB）** |
| ![局域网设备](docs/screens/02-net-lan.png) | ![USB 设备](docs/screens/03-usb.png) |
| **文件管理 · 系统垃圾清理** | **AI 助手 · Agent 模式（工具调用）** |
| ![系统垃圾清理](docs/screens/04-files-junk.png) | ![AI Agent](docs/screens/06-ai-agent.png) |

> 截图均为本机实拍；图中的 IP / MAC / 主机名已打码（如 `10.122.*.*`、`04:EC:D8:xx:xx:xx`、`host-01`），AI 页的接口信息已替换成中性文字。

---

## v2.7 更新 —— 交换机配置助手（Cisco / H3C / 华为）+ 界面与交互优化

侧边栏新增「**交换机**」页（第 3 项，紧挨「网络」）：

| 功能 | 说明 |
|---|---|
| **设备清单** | 名称 / 厂商 / 地址；新增·编辑·删除·测试连通·连接（**双击直接连**）；密码可选是否落盘到 `%LOCALAPPDATA%\opsbox\switches.json` |
| **Telnet 登录** | 纯 socket 自己实现（Python 3.13 已删 telnetlib），处理 IAC 协商；自动认出 `Username:` / `Password:` 提示；思科自动 `enable`；登录后自动关分页（`terminal length 0` / `screen-length disable` / `screen-length 0 temporary`） |
| **SSH** | 装了 `paramiko` 就能用（`pip install paramiko`），没装会提示 |
| **常用命令** | 每个厂商 15 条（版本 / 运行配置 / 接口状态 / IP 接口 / VLAN / MAC 表 / CDP·LLDP 邻居 / 路由表 / 生成树 / 日志 / CPU / 内存 / 电源风扇 / 资产…）；下拉选中即填入，**回车发送** |
| **一键体检（半自动检测）** | 依次跑 8 条常用命令 → 左边**摘要**（型号·版本·运行时长·主机名·接口 UP/DOWN·VLAN 数·MAC 数·邻居数）+ **自动解读**（规则），右边是原始输出 |
| **自动辅助解读** | 规则解读会点出 err-disabled 端口 / DOWN 接口数 / 是否生成树根桥…；点「让 AI 解读」把原始输出发给 AI，要它给「状态总结 + 按优先级的处理建议（带命令） + 信息不足之处」 |
| **改配置前自动备份** | 下发任何配置前，先把 running-config / current-configuration 存到 `%LOCALAPPDATA%\opsbox\switch_backups\<设备>_<时间>_before.txt` |
| **配置下发** | 输入框一行一条 → 确认框（列前 12 条）→ 自动进配置模式（`configure terminal` / `system-view`）→ 逐条下发 → 退出 → 可选 `write memory` / `save` → 再抓一次配置存 `_after.txt` |
| **差异对比** | 改完自动出 unified diff（绿 `+` / 红 `-`）；也能任选两个历史备份手动「对比」 |

新命令行：

```text
opsbox sw list                                          设备清单
opsbox sw add --name core --host 192.168.1.2 --vendor cisco --user admin --password xxx
opsbox sw run core "show version"                       发一条命令
opsbox sw check core [--raw]                            一键体检 + 规则解读
opsbox sw backup core                                   备份配置到本地
opsbox sw apply core "vlan 100" "name test" [--save]    改配置（改前自动备份 + 出 diff）
opsbox sw diff core                                     最近两份备份对比（或 sw diff a.txt b.txt）
opsbox sw rm core
```

**界面与交互优化（v2.7）**

- 侧边栏**分组**（网络 / 系统工具 / 扩展）+ **编号**，`Ctrl+1…9` 直接切页
- **记住窗口大小位置 + 上次停留的页面**（`%LOCALAPPDATA%\opsbox\ui.json`），下次打开就在原位
- **回车即执行**：AI 输入框 `Enter` 发送、`Shift+Enter` 换行；端口扫描目标 / 网段发现 CIDR / 局域网网段 / 大文件阈值 回车直接开跑
- 「集成工具」页**首次进入自动检测**，不用先点「检测」
- 交换机页：双击设备即连；体检 / 备份 / 对比都有「进行中」状态和结果提示；底部状态栏同步

---

## v2.6 更新 —— 集成 GitHub 高星开源运维工具

侧边栏新增「**集成工具**」页，5 个标签：

| 标签 | 作用 | 接的高星项目 |
|---|---|---|
| **工具清单** | 11 个工具一键检测（已装 / 未装 + 版本）；选中未装的点「安装所选中」用 `winget` 一键装；「打开项目主页」跳 GitHub | 见下表 |
| **软件升级 (winget)** | `winget upgrade` 列表 → 「升级选中」/「全部升级」 | microsoft/winget-cli **26.8k★** |
| **osquery 查询** | 10 个预设 SQL（监听端口 / 进程 TOP / 启动项 / 已装软件 / 用户 / 网卡 / 已建立连接 / USB / 服务 / 计划任务）+ 自定义 SQL → 表格 | osquery/osquery **23.9k★** |
| **nmap 服务识别** | `nmap -Pn -sV`：端口 → 服务名 + 版本 | nmap/nmap **14.4k★** |
| **iperf3 测速** | 下拉选公共 iperf3 服务器 → 吞吐 Mbps | esnet/iperf **8.9k★** |

另外 2 个「装了自动加速、没有照常跑」：
- **ripgrep**（BurntSushi/ripgrep **71.2k★**）→ `opsbox grep` 自动改走 rg，快 5~20 倍
- **fd**（sharkdp/fd **45.6k★**）→ `opsbox find` 自动改走 fd（未加体积/时间过滤时）

新命令行：
```
opsbox tools                      列出 11 个工具的检测结果
opsbox tools --install nmap       用 winget 装某个工具（nmap / osquery / iperf3 / glances / fastfetch ...）
opsbox pkg list                   看 winget 可升级列表
opsbox pkg upgrade --all          全部升级
opsbox pkg install <id>           装包        opsbox pkg search <词>  搜包
opsbox osq --presets              看 osquery 预设        opsbox osq --preset 1   执行预设
opsbox osq "SELECT * FROM processes LIMIT 10"
opsbox nmap 192.168.1.1 --ports 1-1024
opsbox iperf <host> [--secs 5] [--reverse]
```
所有集成都是「有就用、没有提示装」，不把依赖硬打进 exe（体积仍 ~13 MB）。

---

## v2.5 更新 —— 开源发布版

- **移除内置的私有 API 配置**：仓库里**不含任何接口地址 / 模型名 / API Key**，也**不提供、不代理、不附送任何公开或免费的模型 / 额度**。
  AI 助手 / Agent 要用，得你自己准备一个 OpenAI 兼容接口（自己申请、自己付费或领额度），任选一种填法：
  1. GUI「AI 设置」里填（存 `%LOCALAPPDATA%\opsbox\ai.json`，格式见 `examples/ai.example.json`）
  2. 环境变量：`OPSBOX_AI_BASE` / `OPSBOX_AI_KEY` / `OPSBOX_AI_MODEL`
- **明确不兼容 Windows 7**（见上方系统要求）
- 补 `LICENSE`（MIT）、`.gitignore`，并加了 `docs/screens/` 界面截图

---

## v2.4 更新 —— 管理员启动 / Agent 脚本权限 / 网络页外设调试

- **启动自动提权**：`opsbox-gui.exe`（以及 `opsbox.exe` 双击 或 `opsbox.exe gui`）启动先 `ShellExecuteW("runas")` 以管理员身份重启；
  用户点「否」或拉不起来 → **自动回退普通模式**继续跑（`opsbox/elevate.py`）。
  自动化/脚本可设 `OPSBOX_NO_ELEVATE=1` 或加 `--no-admin` 跳过；普通子命令（`opsbox usb` 等）不自动提权，避免满屏 UAC。
- **Agent 拿到 bat / ps1 权限**：新增 `run_script` 工具（写 + 跑 `.ps1`/`.bat`：ps1 用 UTF-8 BOM + `-ExecutionPolicy Bypass -File`，
  bat 用 GBK 存盘，脚本落 `%LOCALAPPDATA%\opsbox\scripts\`）；另有 `devlist`（USB/蓝牙/串口一览）、`adb` 工具。
- **网络页新增「外设 / ADB / 串口」标签**（`opsbox/netdev.py` + `opsbox/gui/devtab.py`）：
  - **USB 设备**：`pnputil /enum-devices /connected` 解析（约 0.5s），名称 / 类别 / VID:PID / 数量 / 状态 / 实例 ID，复合设备同名接口合并
  - **蓝牙**：bthserv 服务状态 + 23 个蓝牙设备的列表；「打开蓝牙设置」/「重启蓝牙服务」（需管理员）
  - **无线 ADB**：自动找 adb.exe（实测 `C:\platform-tools\adb.exe`）；刷新设备 / 连接 ip:port / 断开 / 扫局域网 5555 / mdns
  - **串口调试**：注册表 `SERIALCOMM` 列 COM + 友好名（本机 7 个）；打开 / 关闭 / 发送（可自动 \r\n）/ 120ms 轮询接收；
    8N1 用 Win32 API（CreateFileW/SetCommState/ReadFile/WriteFile）直连，不依赖 pyserial
- 命令行：`opsbox usb` / `opsbox bt` / `opsbox adb devices|connect|disconnect|scan|mdns` / `opsbox com list|send|read`

---

## v2.3 更新 —— AI 助手升级为 Agent（基于 pi agent 魔改）

- 新增 `opsbox/agent.py`：照 pi agent（earendil-works/pi，极简 agent harness）的 **agent loop** 复刻 + 魔改 ——
  模型 → `tool_calls` → 本地执行 → 结果回填 → 再问模型 ……（最多 12 步）→ 最终答复
- 工具（OpenAI function calling，模型支持 `tools`/`tool_calls` 即可）：
  - pi 同款四件套：`bash`（cmd/ps，静默窗口）、`read`、`write`、`edit`
  - opsbox 魔改：`sysinfo`、`bigfiles`（剪枝）、`clean_scan`、`lan`、`dnsdiag`、`startup`、`ports`
- GUI「AI 助手」页：新增 **Agent 模式** 勾选（默认开），对话里逐步显示 `🔧 工具名 参数` / `↳ 结果` / 最终答复
- 命令行：`opsbox agent "<任务>"`（`--max-steps 12`、`--model <模型名>`、`--context`）
- 实测：`opsbox agent "先看下 DNS 正不正常…"` → 自动调 `dnsdiag` → 结论；GUI 里调 `sysinfo` → 内存 / C 盘结论
- Rust 版 `ai` 仍是单轮调用（未做 agent loop）

---

## v2.2 更新

- **AI 接口不内置**：改成自己填（ai.json / 环境变量）；「AI 助手」页顶部有 **拉取模型列表** 按钮，
  拉到后在下拉框里选一个即可替换模型并保存到 `%LOCALAPPDATA%\opsbox\ai.json`
- **静默执行**：所有外部命令（cmd / powershell / ping / tracert / netsh / ipconfig / tasklist / sc / netstat / arp）
  统一 `CREATE_NO_WINDOW`，GUI 里执行不再闪黑框
- **C 盘大文件扫描改成剪枝算法**：目录大小缓存（`%LOCALAPPDATA%\opsbox\dirsize_cache.json`，1 小时有效）
  → 扫之前先看目录大小，小于阈值整棵剪掉 → 只往大目录里钻；
  实测用户目录 50MB 阈值：首次 59.5s → 第二次 18.5s（结果完全一致）
- **Rust 版**：`opsbox-rs/`（零外部依赖，`cargo build --release` 得单个 `opsbox-rs.exe`）：
  `exec cmd|ps`（静默）、`sysinfo`、`scan`（剪枝扫描）、`lan`、`clean-size`、`ai`

---

| 文件 | 说明 |
|---|---|
| `opsbox-gui.exe` | **图形界面版**（双击即开，无控制台窗口） |
| `opsbox.exe` | **命令行版**（全部子命令，也能 `opsbox gui` 开界面） |

工作区根目录各放了一份，`.\dist\` 里是同一份产物。源码在 `.\`（本目录）。

---

## 一、图形界面（opsbox-gui.exe）

### 1) 主页 — 设备总览
设备型号 / Windows 版本号(Build) / CPU / 内存(条数·频率) / 显卡 / 上次启动；
**硬盘健康**：型号·容量·SSD·健康状态·寿命%·温度·通电时长（寿命需管理员，页面上有「以管理员身份重启」按钮）；
**存储剩余**：C:\ D:\ 进度条。按钮：刷新 / 复制信息 / 发给 AI 分析。

### 2) 网络（6 个标签页）

**① 连接信息** — 每块网卡 IPv4/掩码/网关/DNS/是否活动 + 四张卡片：
`本机 IP`、`上级节点(网关)`、`上上级节点(tracert 第2跳)`、`探测目标`；
「扫描同网段设备 →」一键跳到局域网页。

**② 局域网设备（新）** — 扫描同网段：
- `ping 存活 → ARP 拿 MAC → 反查主机名 → 常见端口指纹猜类型`（打印机/摄像头/Windows/RDP/网关…）
- 自动填当前网段（如 192.168.1.0/24），一键「扫描本网段」
- 选中一台设备后有这些按钮：
  - **Ping 选中（手动 1 次）** → 回填延迟列（绿<100ms / 黄 / 红=超时）
  - **短 Ping（4 次）**
  - **长 Ping 开关（持续）** → `ping -t`，实时把平均延迟写回该行
  - **停止全部**
  - **自动刷新 (30s)** 勾选框 → 每 30 秒把所有已知设备 ping 一遍并更新在线状态

**③ DNS 检查** — 系统 DNS 配置 / hosts 改写 / 解析耗时 / 逐个 DNS 应答 / 与公共 DNS 对比；
**【DNS 测速排行】新**：并发给 11 个公共 DNS（阿里/腾讯/114/百度/字节/Google/Cloudflare/Quad9）测速，
给出排名 + 延迟 + 解析结果，并告诉你「最快的 DNS 是 xxx」（可在诊断修复页一键改过去）。

**④ 诊断修复（新，思路移植自开源项目 aicbbuu/aicbbuu-network-tools）**
- **一键分层诊断**：网关 → 公网 TCP443(裸 IP，不掺 DNS) → DNS 解析 → HTTPS 请求，
  自底向上出「证据链」，前面不通就不下后面的结论，最后给结论 + 建议；
- **修复动作**（10 个按钮，每个都先弹确认框，写明将执行的完整命令 / 影响 / 是否断网 / 是否要重启 / 风险等级）：
  清空 DNS 缓存、查看 IP 配置、查看 Winsock 目录、重新获取 IP、重置 WinHTTP 代理、
  重置 TCP/IP 协议栈、重置 Winsock 目录、DNS 改阿里、DNS 改腾讯、DNS 改回 DHCP。
  需要管理员的会走 UAC 提权（`ShellExecuteW runas`）。

**⑤ Ping 测试** — 短 ping(4 次) / 长 ping(持续) / 停止，实时统计 发送·接收·丢失·最短·平均·最长。

**⑥ 外设 / ADB / 串口（v2.4 新）** — USB 设备（pnputil 枚举，VID:PID）/ 蓝牙（bthserv 状态 + 设备列表 + 重启服务）/
无线 ADB（连接 ip:port、扫局域网 5555、mdns）/ 串口调试（COM 列表、8N1 打开·发送·接收，Win32 API 直连）。

### 3) 交换机配置助手（v2.7 新）
见上方「v2.7 更新」：设备清单 · Telnet/SSH 登录 · 常用命令 · 一键体检 · AI 解读 · 改前自动备份 · 差异对比。

### 4) 文件管理
- 选 **C:\ 或 D:\** + 阈值(MB) → **扫描大文件**（多线程 scandir + 小顶堆，用户目录 166s→30s，带进度）
- 每个大文件给出规则化的清理建议（临时文件/缓存/日志/安装包/视频/系统文件…）
- **【AI 标注可清理性】新**：把「序号|大小|路径」发给 AI，要求返回 JSON
  `{"items":[{"i":0,"label":"clean|suspect|keep","why":"..."}]}`，
  回填后**整行上色**：🟩 绿=可清理 / 🟨 黄=疑似可清理 / 🟥 红=不能清理，并在「清理建议」列显示 AI 理由；
  「全选 AI·可清理」一键勾选
- 勾选 → **删除选中（移到回收站）**（`SHFileOperationW`，可恢复）
- 另两页：**系统垃圾清理**（%TEMP% / Windows\Temp / 缩略图缓存 / WER / 更新缓存 / 浏览器缓存 / 回收站 / Windows.old…）
  和 **目录占用**排行

### 5) 命令执行 / 6) 端口扫描 / 7) 启动项 / 8) 集成工具 / 9) AI 助手
- **启动项（新）**：每行带上**应用图标**（`SHGetFileInfoW`→HICON→GetDIBits→tk.PhotoImage，纯 ctypes），
  禁用/恢复/删除/打开位置不变
- **AI 助手（新）**：
  - 接口要自己配：在「AI 设置」里填任意 OpenAI 兼容接口（Base URL / API Key / 模型名），或设环境变量
    `OPSBOX_AI_BASE` / `OPSBOX_AI_KEY` / `OPSBOX_AI_MODEL`，或写 `%LOCALAPPDATA%\opsbox\ai.json`
  - 也支持读本机 Hermes 配置（`%LOCALAPPDATA%\hermes\config.yaml`）里的 providers（这台机器装了 Hermes 才读得到）
  - **本项目不提供任何公开 / 免费的模型**：用哪个模型、Key 从哪来，全由你自己准备
  - **自动回退**：主接口报 quota/403/402/503/429 时自动切到下一个已配置的候选，并在对话里提示切换
  - 「拉取模型列表」：填好 Base URL + Key 后可拉 `/models`，在下拉里选模型

---

## 二、命令行（opsbox.exe）

```text
opsbox.exe gui                                  图形界面
opsbox.exe hw                                   设备详情（型号/版本/配置/硬盘健康）
opsbox.exe trace 223.5.5.5                      上级节点 / 上上级节点

opsbox.exe lan [CIDR]                           局域网设备扫描（ping+ARP+端口指纹）
opsbox.exe netdiag                              分层网络诊断（网关→TCP443→DNS→HTTPS）
opsbox.exe dnsbench [domain]                    公共 DNS 测速排行
opsbox.exe fix flushdns|winsock_reset|tcp_reset|dns_ali|dns_tencent|dns_dhcp ...
opsbox.exe dnsdiag www.baidu.com                DNS 排查（hosts/耗时/公共 DNS 对比）

opsbox.exe clean [--clean] [--all]              C 盘清理扫描/清理
opsbox.exe bigfiles C:\ --min-mb 100            大文件 + 清理建议
opsbox.exe startup [list|disable|enable|delete] 启动项管理

opsbox.exe sw list|add|rm|run|check|backup|apply|diff   交换机配置助手（Cisco / H3C / 华为）

opsbox.exe ai "问题" [--context]                问 AI（--status 看当前配置）
# 原有：cmd / ps / run / read / write / ls / find / grep / hash / tail / scan / discover
#       ping / dns / net / ports / du / sysinfo / top / proc / kill / svc / disk / env / whoami / batch / shell
```

所有子命令支持 `--json` 与 `--out FILE`。

---

## 三、参考 / 借鉴的开源项目

| 项目 | 借鉴点 | 落地 |
|---|---|---|
| [aicbbuu/aicbbuu-network-tools](https://github.com/aicbbuu/aicbbuu-network-tools) | 「证据链」分层诊断（网关→TCP443→DNS→HTTPS）+ 修复动作（带风险/断网/重启说明、UAC 提权、命令原文确认） | `opsbox/netdiag.py` + 网络「诊断修复」页 |
| [Hmily-LCG/52pojie-Netdiag](https://github.com/Hmily-LCG/52pojie-Netdiag) | 一键修复 / DNS 劫持检测 / 访问异常排查的思路 | 诊断修复 + DNS 检查项 |
| [Levanll/LanPulse](https://github.com/Levanll/LanPulse) | Windows 网络体检项组织（14 项检测 / 根因规则） | DNS 检查项 + 诊断建议 |
| [YUNMO-universe/github-net-tuner](https://github.com/YUNMO-universe/github-net-tuner) | DNS 测速/择优 | `dnscheck.benchmark_dns()` |
| giampaolo/psutil、glances、nmap、systeminformer、btop、fastfetch、osquery | 系统/进程/端口扫描 | 见 v1 章节 |
| [BurntSushi/ripgrep](https://github.com/BurntSushi/ripgrep) 71.2k★ | 超快全文搜索 | `opsbox grep` 自动改用 rg |
| [sharkdp/fd](https://github.com/sharkdp/fd) 45.6k★ | 超快文件查找 | `opsbox find` 自动改用 fd |
| [nicolargo/glances](https://github.com/nicolargo/glances) 34.1k★ | 监控看板 | 工具清单检测 + `glances -w` 提示 |
| [microsoft/winget-cli](https://github.com/microsoft/winget-cli) 26.8k★ | 包管理 | 集成工具页「软件升级」+ `opsbox pkg` |
| [fastfetch-cli/fastfetch](https://github.com/fastfetch-cli/fastfetch) 25.7k★ | 一屏系统信息 | 工具清单检测 |
| [osquery/osquery](https://github.com/osquery/osquery) 23.9k★ | SQL 查主机 | 集成工具页「osquery 查询」+ `opsbox osq` |
| [bee-san/RustScan](https://github.com/bee-san/RustScan) 21.0k★ | 超快端口扫描 | 工具清单检测 |
| [muesli/duf](https://github.com/muesli/duf) 15.4k★ | 磁盘占用 | 工具清单检测 |
| [nmap/nmap](https://github.com/nmap/nmap) 14.4k★ | 服务/版本识别 | 集成工具页「nmap 服务识别」+ `opsbox nmap` |
| [bootandy/dust](https://github.com/bootandy/dust) 12.9k★ | 目录占用排行 | 工具清单检测 |
| [esnet/iperf](https://github.com/esnet/iperf) 8.9k★ | 吞吐测速 | 集成工具页「iperf3 测速」+ `opsbox iperf` |

---

## 四、源码结构

```
opsbox\
├─ opsbox\
│   ├─ cli.py         命令行入口
│   ├─ shellrun.py    cmd / powershell / 进程（超时、流式、编码）
│   ├─ fileops.py     文件读写 / 查找 / 哈希 / tail
│   ├─ scanners.py    scan / discover / ping / dns / net / ports / du
│   ├─ sysinfo.py     sysinfo / top / proc / kill / svc / disk / env / whoami
│   ├─ cleanup.py     清理分类 / 回收站删除 / 大文件多线程扫描 / 清理建议
│   ├─ dnscheck.py    DNS 排查 + DNS 测速排行（自带 DNS 客户端）
│   ├─ netdiag.py     分层诊断 + 修复动作（移植自 aicbbuu-network-tools）
│   ├─ netinfo.py     网卡/IP/网关/DNS、tracert、短/长 ping、局域网扫描
│   ├─ hardware.py    设备信息（CIM：型号/CPU/内存/GPU/硬盘健康/存储）
│   ├─ startup.py     启动项（注册表 + 启动文件夹 + 备份恢复）
│   ├─ icons.py       exe/lnk 图标 → tk.PhotoImage（纯 ctypes）
│   ├─ ai.py          AI 接入（OpenAI 兼容：ai.json / 环境变量 / Hermes 配置）+ 候选回退
│   ├─ agent.py       Agent 内核（pi agent 式 agent loop + 14 个工具）
│   ├─ netdev.py      USB / 蓝牙 / 无线 ADB / 串口（Win32 API）
│   ├─ elevate.py     启动提权（runas），失败回退普通模式
│   ├─ switchnet.py   交换机助手核心（Telnet/SSH 会话、命令集、体检解读、备份、diff）
│   ├─ integrations.py 11 个高星工具注册表 + winget 安装
│   └─ gui\           tkinter 界面
├─ main.py / main_gui.py   两个入口
├─ build.bat / build.ps1
├─ docs\screens\    README 用的界面截图
└─ dist\opsbox.exe、dist\opsbox-gui.exe
```

## 五、重新打包

```bat
pip install psutil pyinstaller
build.bat
```

---

## 六、注意事项

- 局域网扫描 / 端口指纹 / `fix` 这些请只对自己有权限的网络使用；`fix` 里写操作会弹 UAC，高危项有二次确认。
- 硬盘寿命/温度、`Get-StorageReliabilityCounter` 需要管理员。
- AI：本仓库不内置任何 Key，**也不提供任何免费的公开模型**——接口和 Key 都得你自己准备（「AI 设置」里填 Base URL / Key / 模型）。主用失败会自动回退到下一个已配置候选。
- 清理永远跳过 exe 解压目录/自身目录/`%LOCALAPPDATA%\opsbox`，不会把自己删掉。
- 交换机配置下发只对**你有权限的设备**用；每次下发前都会自动备份，改完会出 diff，`--save`/勾选「保存」才会写进启动配置。

MIT License（见 `LICENSE`）。
