# piano-88-key-lights

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

English | [简体中文](README_zh.md)

An open-source interactive 88-key digital piano LED strip follow-along system: **lights point accurately to the exact key to press**, with a mobile web UI for song selection, follow-along practice, LED-to-key calibration, and device management.

## Architecture

- **Firmware (`firmware/`)**: ESP-IDF firmware running on **ESP32-S3-Zero (4MB)**.
  - Direct USB Host MIDI input from an 88-key digital piano, driving a 288-LED addressable strip with subpixel key alignment.
  - Supports BLE-MIDI, web-based follow-along practice, dual-slot Wi-Fi provisioning with automatic fallback, and offline-signed anti-rollback OTA updates (`manifest_verify.c`).
  - Core algorithms and LED geometry mapping live in `firmware/experimental/` with host-side regression tests.
- **Server (`server/`)**: FastAPI backend (Python 3.11+) for device management, quality-check telemetry, music library APIs, signed release manifest verification, and cross-end contract tests.
- **Web Frontend (`server/*.mjs`)**: Song library, follow-along stage, and calibration/quality-check UI with a native Node.js test suite.
- **Scripts & Tools (`scripts/`, `tools/`)**: Host-side firmware integration test runners, release input assembly, offline signing helpers, and dual-slot Wi-Fi utilities.

## Repository Structure

```text
.
├── firmware/        # ESP32-S3-Zero firmware & host-side experimental/test modules
├── server/          # FastAPI backend, web frontend (.mjs), and automated test suites
├── scripts/         # Host-side regression tests, release assembly, and offline signing scripts
├── tools/           # Admin & ops helper tools (configured via environment variables)
├── prototypes/      # Visual & interaction prototypes
├── docs/hardware/   # Wiring diagrams, test point references, and BOMs
├── .env.example     # Server environment variable template
└── LICENSE          # MIT License
```

## Hardware Wiring & BOM

Hardware diagrams and bills of materials are located in [`docs/hardware/`](docs/hardware/):

- **Full Pin-to-Pin Wiring Diagram**: [`整机-引脚对引脚接线图-v1.png`](docs/hardware/整机-引脚对引脚接线图-v1.png)
- **Perfboard Wiring & Backside Test Points**: [`洞洞板实验-同色接线图-v2.png`](docs/hardware/洞洞板实验-同色接线图-v2.png), [`洞洞板背面-同色分步接线-v3.png`](docs/hardware/洞洞板背面-同色分步接线-v3.png)
- **Driver Board Multimeter Test Points**: [`驱动板-完整接口表笔测试图-v3.png`](docs/hardware/驱动板-完整接口表笔测试图-v3.png)
- **Bills of Materials (BOM)**: [`洞洞板实验-BOM.csv`](docs/hardware/洞洞板实验-BOM.csv), [`淘宝配单-BOM.csv`](docs/hardware/淘宝配单-BOM.csv)

![Full Pin-to-Pin Wiring Diagram](docs/hardware/整机-引脚对引脚接线图-v1.png)

## Quick Start

### 1. Prerequisites

- **Python 3.11+** (required by the server and music service)
- **Node.js 18+** (for frontend unit tests)
- **ESP-IDF** (if building and flashing ESP32-S3 firmware)

### 2. Install Server Dependencies

```bash
python3.11 -m venv .venv
source .venv/bin/activate        # Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r server/requirements.txt
```

Copy the environment variable template and fill in your own values:

```bash
cp .env.example .env
```

> Security note: All secrets, admin password hashes, OTA public keys, and reverse-proxy settings are injected via environment variables. Never commit `.env` files or private signing keys.

### 3. Run Tests

**Server Tests (pytest)**

```bash
cd server
python -m pytest -q tests
```

**Frontend Tests (Node.js)**

```bash
cd server
node --test tests/*.test.mjs
```

> Note: Run the frontend tests from inside the `server/` directory.

**Firmware Host-Side Regression Tests (no hardware or network required)**

```bash
python scripts/run_integration_host_local.py --suite all
```

You can also run an individual suite: `--suite core | command | follow | handoff | lights | calibration | lease | ota`.

## Security & OTA Design

- **Loopback by default**: The server binds to `127.0.0.1:9310` by default. Place it behind a reverse proxy (e.g., Nginx or Cloudflare Access) for public exposure and configure `PIANO_ALLOWED_ORIGINS`.
- **Offline signing & anti-rollback**: The server only stores the public DER key (`PIANO_MANIFEST_PUBLIC_KEY_DER_B64`); private signing keys stay offline. The device enforces an NVS sequence high-water mark to reject downgrade manifests.

## License

This project is licensed under the [MIT License](LICENSE).
