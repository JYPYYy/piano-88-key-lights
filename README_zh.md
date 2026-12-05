# piano-88-key-lights（88 键电钢琴灯带跟弹系统）

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

[English](README.md) | 简体中文

一套面向 88 键电钢琴的开源灯带互动与跟弹系统：**让灯珠精准指向当前该按的琴键**，支持手机网页选曲、跟弹、灯位校准与设备管理。

## 系统组成

- **固件（`firmware/`）**：基于 ESP-IDF，运行在 **ESP32-S3-Zero (4MB)** 上。
  - USB Host 直连电钢琴读取 MIDI 信号，驱动 288 颗可寻址灯珠精准指键；
  - 支持 BLE-MIDI 与网页端联动跟弹、双槽 Wi-Fi 配置与试切回退；
  - 支持离线签名校验的防降级安全 OTA（`manifest_verify.c` 高水位序号校验）；
  - 核心算法与灯带几何映射位于 `firmware/experimental/`，支持在主机侧直接跑回归测试。
- **服务端（`server/`）**：基于 FastAPI（Python 3.11+），提供设备管理、质检同步、曲库接口与发布清单校验，以及跨端契约守卫测试。
- **网页前端（`server/*.mjs`）**：选曲、跟弹与质检面板，附带 Node 原生测试套件。
- **工具与脚本（`scripts/`、`tools/`）**：主机侧固件集成测试、离线签名辅助、双槽 Wi-Fi 管理等。

## 目录结构

```text
.
├── firmware/        # ESP32-S3-Zero 固件源码与主机侧实验/测试模块
├── server/          # FastAPI 后端、网页前端 (.mjs) 与全量自动化测试
├── scripts/         # 主机侧回归测试、发布输入树组装与离线签名脚本
├── tools/           # 管理与运维辅助工具（均通过环境变量配置）
├── prototypes/      # 视觉与交互原型
├── docs/hardware/   # 整机接线图、洞洞板/驱动板测点图与 BOM 清单
├── .env.example     # 服务端环境变量模板
└── LICENSE          # MIT 开源协议
```

## 硬件接线与 BOM

硬件图纸与物料清单位于 [`docs/hardware/`](docs/hardware/)：

- **整机引脚对引脚接线图**：[`整机-引脚对引脚接线图-v1.png`](docs/hardware/整机-引脚对引脚接线图-v1.png)
- **洞洞板接线与背面测点**：[`洞洞板实验-同色接线图-v2.png`](docs/hardware/洞洞板实验-同色接线图-v2.png)、[`洞洞板背面-同色分步接线-v3.png`](docs/hardware/洞洞板背面-同色分步接线-v3.png)
- **驱动板万用表测点参考**：[`驱动板-完整接口表笔测试图-v3.png`](docs/hardware/驱动板-完整接口表笔测试图-v3.png)
- **物料清单（BOM）**：[`洞洞板实验-BOM.csv`](docs/hardware/洞洞板实验-BOM.csv)、[`淘宝配单-BOM.csv`](docs/hardware/淘宝配单-BOM.csv)

![整机引脚对引脚接线图](docs/hardware/整机-引脚对引脚接线图-v1.png)

## 快速开始

### 1. 环境要求

- **Python 3.11+**（服务端与音乐服务使用了 Python 3.11 语法特性，请勿使用 3.9/3.10）
- **Node.js 18+**（运行前端单元测试）
- **ESP-IDF**（如需编译烧录 ESP32-S3 固件）

### 2. 安装服务端依赖

```bash
python3.11 -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r server/requirements.txt
```

复制环境变量模板并按需填写：

```bash
cp .env.example .env
```

> 安全提示：所有密钥、管理员口令哈希、OTA 公钥与反向代理配置均通过环境变量注入，严禁提交真实 `.env` 或签名私钥到代码仓库。

### 3. 运行测试

**服务端全量测试（pytest）**

```bash
cd server
python -m pytest -q tests
```

**前端测试（Node）**

```bash
cd server
node --test tests/*.test.mjs
```

> 注意：前端测试需要在 `server/` 目录下执行。

**固件主机侧回归测试（无需硬件、不联网）**

```bash
python scripts/run_integration_host_local.py --suite all
```

支持按套件单独运行：`--suite core | command | follow | handoff | lights | calibration | lease | ota`。

## 安全与 OTA 设计要点

- **默认只监听回环**：服务端默认绑定 `127.0.0.1:9310`，如需公网访问请置于反向代理（如 Nginx / Cloudflare Access）之后并配置 `PIANO_ALLOWED_ORIGINS`。
- **离线签名与防降级**：服务端仅保存公钥 DER（`PIANO_MANIFEST_PUBLIC_KEY_DER_B64`），私钥离线保管；设备端通过 NVS 序号高水位拒绝旧版本清单，防止远程降级攻击。

## 开源协议

本项目基于 [MIT License](LICENSE) 开源。
