# 独立音乐服务运行边界

音乐入口是 `music_service.py`，必须使用 **Python 3.11 或更新版本**。认证登录和 MIDI 上传使用 `asyncio.timeout`；Python 3.9 不支持。入口在导入业务模块前检查版本，避免看似启动正常、登录才报错。

`requirements.txt` 的 Python 3.9 注释针对原设备后端，不是音乐服务运行版本承诺。音乐服务应使用自己的 Python 3.11+ 虚拟环境；不要修改设备后端环境，也不要向系统或 Hermes 环境安装依赖。Windows Python 3.13 全新独立虚拟环境已按该文件安装成功，`pip check` 无冲突，真实 CLI 两次启动、网页和鉴权负例通过；ARM Python 3.11.13 全新独立虚拟环境也已按该文件安装成功，`pip check` 无冲突，实际 CLI 两次启动及 SIGTERM 关闭通过；本地新增版本检查已同步至 ARM 隔离入口，并在独立环境重新完成两次真实启停验证。

在独立环境准备好并安装 `requirements.txt` 后，从 server 目录启动：

```text
python -B music_service.py --data-dir <已存在的绝对目录> --origin http://127.0.0.1:19317 --port 19317
```

- 只监听 `127.0.0.1`，不直接提供手机局域网或公网访问。
- 数据目录保存 `library.sqlite` 和 `accounts.sqlite`；不能使用会自动清理的临时目录作为正式数据目录。
- 默认无账号、无模拟端点。账号初始化尚需独立受控流程；不要在启动代码中植入默认密码。
- `--simulation` 仅启用隔离握手模拟，不代表真实按键判定或设备控制。模拟会话只在内存中，重启不保留。
- 保持单进程。启动入口固定一个 worker，且不信任转发头。
- 本文不是常驻安装或公网发布批准。手机 HTTPS 入口、常驻服务、生产账号与设备练习联动均尚未完成。

## 常驻配置候选（未安装）

`deploy/piano-music.service.candidate` 已在 ARM 通过 `systemd-analyze verify`，只代表配置解析通过。未创建 `piano-music` 用户，未安装 `/opt/piano-music`，未启用 unit，未验证 systemd 下的实际运行和限制。

候选采用独立用户、独立数据目录、仅回环访问、单进程、失败重启和 journal 日志；不启用模拟，不存放账号密码，不接设备生产后端。512 MiB 内存和 50% CPU 是候选限制，尚未负载验证。安装前必须核对端口占用、代码和虚拟环境所有权、独立账号初始化与重启后持久化；手机入口需要另行确定 HTTPS 和访问授权，不能直接把现有设备域名转发到此服务。

已验证范围：Windows Python 3.13 与 ARM Python 3.11 的实际 CLI 启停；ARM SIGTERM 后应用关闭完成和端口释放；应用重建后的曲库、账号、会话及注销持久化回归。Windows 新环境验证记录：`.tmp/music-cli-zvoywr41/evidence.json`。Windows 停止后端口释放使用最多 10 秒有界等待，不声称优雅退出；ARM 已验证应用关闭完成。ARM 全新环境证据在远端隔离目录 `.tmp/music-cli-arm-q833nr4b/evidence.json`，虚拟环境为 `.tmp/music-clean-venv-20260909`；未借用诊断或 Hermes 环境运行。以上不等于断电恢复、常驻部署或实机验收。
