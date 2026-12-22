<div align="center">

<img src="resources/icons/app.ico" width="72" alt="Python Control Center" />

# Python Control Center

### Windows 桌面级 Python 程序统一管控台

> 让散落的 Python 脚本，成为一支**可观测、可编排、可告警**的进程舰队。

![Platform](https://img.shields.io/badge/platform-Windows-0078D6?logo=windows&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![GUI](https://img.shields.io/badge/GUI-PySide6-41CD52)
![Database](https://img.shields.io/badge/Storage-SQLite-003B57?logo=sqlite&logoColor=white)
![Version](https://img.shields.io/badge/version-v1.0.0-0EA5E9)
![Status](https://img.shields.io/badge/status-stable-brightgreen)

[核心能力](#-核心能力) · [架构设计](#-架构设计) · [快速开始](#-快速开始) · [回调与告警](#-回调与告警) · [安全边界](#-安全边界) · [关于作者](#-关于作者)

</div>

---

## 为什么需要它

一台 Windows 机器上跑着十几个彼此独立的 Python 程序：机器人、采集脚本、定时任务、小游戏、内部工具……它们分散在不同目录、用着不同版本的解释器、各自开一个黑框，出错了没人知道，重启要一个一个翻路径。

**Python Control Center** 不作为框架接管你的代码，也不合并源码，而是以「控制台」的姿态统一纳管：

- **不改写**任何原始 `.py` 文件，不重建目录结构；
- **不绑定**单一解释器，每个程序可独立指定 Python 3.8 / 3.11 / 3.12 或 venv；
- **不入侵**业务逻辑，仅通过子进程生命周期、标准输出与进程指标实现管控；
- **数据落本地**，配置、数据库、日志全部保存在程序所在目录，不写 C 盘。

---

## 核心能力

| 能力域 | 说明 |
|---|---|
| **智能扫描登记** | 递归发现 `.py` / `.pyw` / `.lnk` / `.bat` / `.cmd`，自动剪枝 `.venv`、`site-packages`、`__pycache__` 等目录，支持中文路径与长路径；快捷方式可解析真实目标 |
| **生命周期编排** | 单独启停、批量启停、分组顺序启动（可调间隔）、开机自启、异常自动重启与连续失败保护；用户主动停止不触发重启 |
| **实时可观测** | 后台线程采集 CPU、内存、线程数、运行时长与 PID；总览仪表盘、独立监控页、进程树安全终止 |
| **日志中枢** | 按「程序 + 日期」分目录归档，自动轮转；后台检索与导出不卡界面，支持「单独启动并附带实时日志窗口」 |
| **多版本环境治理** | 自动识别系统 Python 与虚拟环境，校验解释器可用性、读取版本与依赖清单，为不同脚本匹配不同解释器 |
| **事件回调与告警** | 内置仅绑定 `127.0.0.1` 的 HTTP 服务；启动失败 / 异常退出 / 自动重启 / 重启上限等事件可 POST 推送至外部服务器、QQ 机器人或 Webhook，支持自定义端口与访问令牌 |
| **桌面常驻体验** | 深色科技主题、最小化到系统托盘、单实例防重复、配置备份与恢复、一键打包为单文件 EXE |

---

## 架构设计

```mermaid
flowchart LR
    subgraph UI["展示层 · PySide6"]
        D["总览仪表盘"] & P["程序与分组"] & M["实时监控"] & L["日志中心"] & W["回调推送"]
    end

    subgraph CORE["控制层"]
        PM["ProcessManager\nQProcess 进程编排"]
        MON["Monitor\n后台指标采集"]
        LOG["LogCenter\n日志归档 / 检索"]
        CB["CallbackService\nHTTP 服务与事件推送"]
        SCAN["Scanner\n目录与快捷方式扫描"]
        ENV["EnvironmentManager\n解释器识别"]
    end

    subgraph DATA["持久层"]
        DB[("SQLite\n8 张表")]
        FS[("本地文件\nconfig / data / logs")]
    end

    subgraph TARGET["被纳管进程"]
        PY1["script_a.py · Python 3.12"]
        PY2["bot_b.py · venv"]
        PY3["tool_c.py · Python 3.8"]
    end

    UI --> CORE
    CORE --> DATA
    PM --> TARGET
    MON -.->|psutil 进程树| TARGET
    LOG -.->|stdout / stderr| TARGET
    CB -->|JSON POST| EXT["外部 Webhook / 机器人"]
    EXT -.->|GET /api/status| CB
```

---

## 快速开始

### 方式一：直接运行打包版（推荐）

下载 [`build/dist/PythonControlCenter.exe`](build/dist/PythonControlCenter.exe) 到任意非 C 盘目录，双击运行即可；配置、数据库与日志会自动在 EXE 同级目录生成。

### 方式二：源码运行

```bash
# 环境要求：Windows + Python 3.11+
pip install -r requirements.txt
python main.py

# 启动管理中心并自动运行 ID=3 的程序
python main.py --launch 3
```

### 重新打包单文件 EXE

```bash
python build/build_exe.py
```

构建中间产物位于 `G:/Temp/pcc_build_tmp` 并自动清理，最终仅保留最新 `build/dist/PythonControlCenter.exe`。

---

## 回调与告警

管理中心提供两个彼此独立的地址，详见 **[回调调用说明.md](回调调用说明.md)**：

| 地址 | 默认端口 | 作用 |
|---|---|---|
| 本机内置服务 | `http://127.0.0.1:8765` | 供外部查询状态、事件与健康检查 |
| 回调推送目标 | `http://127.0.0.1:8765/api/callback` | 程序异常时由管理中心主动 POST 一条 JSON |

已内置接口：`GET /api/status`、`GET /api/events`、`GET /api/health`、`POST /api/callback`，以及默认关闭的 `POST /api/command`（远程启停）。

```bash
curl http://127.0.0.1:8765/api/status
```

推送采用后台线程，单次超时 4 秒并自动重试 1 次；可配置 `X-Token` / `Authorization: Bearer` 让接收端校验来源。本体进程与本体端口已做屏蔽，不会自触发告警或回环事件。

---

## 安全边界

- **文件只读**：始终不修改、不删除、不合并用户已有的 Python 源文件；移除登记仅删除管理记录。
- **精准终止**：停止操作只结束目标 PID 及其递归子进程，并校验进程创建时间，避免 PID 复用误杀。
- **本体保护**：「一键结束所有 Python 进程」会保护管理中心自身并需二次确认；本体不会出现在 `/api/status` 列表中。
- **本地优先**：HTTP 服务仅绑定 `127.0.0.1`，远程控制默认关闭；所有开机启动操作均需用户确认。
- **零 C 盘写入**：数据目录随程序所在位置，兼容中文目录与 Windows 长路径。

---

## 目录结构

```text
PythonControlCenter/
├── main.py                      # 应用入口、单实例、主题与全局异常捕获
├── core/
│   ├── database.py              # SQLite 8 表、配置导入导出与备份
│   ├── process_manager.py       # QProcess 启停、自动重启、进程树安全终止
│   ├── monitor.py               # 后台 CPU / 内存 / 线程采集
│   ├── logger.py                # 按程序与日期归档、轮转、检索与导出
│   ├── scanner.py               # 目录扫描与快捷方式解析
│   ├── environment_manager.py   # 解释器与虚拟环境识别
│   ├── webhook.py               # 本机 HTTP 服务与事件推送
│   ├── startup.py               # 开机启动管理
│   └── paths.py                 # 路径安全与资源定位
├── ui/                          # 11 个功能页面与通用组件
├── resources/                   # 深色主题 QSS、图标与作者头像
├── tests/                       # 20 轮功能与 UI 适配自检脚本
├── build/                       # PyInstaller 配置与最新单文件 EXE
├── requirements.txt
└── 回调调用说明.md
```

---

## 关于作者

<div align="center">

<img src="resources/icons/avatar_round.png" width="96" alt="白镜璃" />

### 白镜璃

*Python Control Center 开发者 · 持续维护*

| 联系方式 | 号码 |
|---|---|
| 开发者 QQ | `319882348` |
| 交流 QQ 群 | `123425947` |

</div>

---

<div align="center">

**Python Control Center** · 为 Windows 上每一位需要同时照看多个 Python 程序的人而做。

</div>
