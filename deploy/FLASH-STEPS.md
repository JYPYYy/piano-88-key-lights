# 首次烧录步骤（ESP32-S3-Zero）

本文件随交付包一起发出。**所有地址来自本次构建实际生成的 `flash_args`，不是惯例推测。**
换一次构建就必须重新按那一包的 `flash_args` 来，不能把这里的地址套到别的 `.bin` 上。

---

## 0. 动手前的硬性前提

- **只接 S3-Zero 一块板**，一根 USB 数据线直连电脑。
- **断开钢琴、断开灯带、断开外部 5V 电源。** 电脑 USB 与外部 5V 不得在无隔离的情况下并接。
- 确认这根线是**数据线**不是只供电的充电线。
- 本步骤由你本人执行。我不会自动烧录，也不会远程碰你的串口。

## 1. 装烧录工具（本机当前没装）

```bash
pip install esptool
```

装完确认：

```bash
python -m esptool version
```

## 2. 找到端口

插上板子后，Windows 设备管理器的"端口 (COM 和 LPT)"里应出现一个新条目。
S3 用的是芯片原生 USB-Serial-JTAG，Win11 通常免装驱动。

```bash
python -m esptool --chip esp32s3 chip_id
```

这条命令会自己找端口。如果找不到，用 `-p COMx` 明确指定。

## 3. 进下载模式（只在自动进入失败时才需要）

板上有 BOOT 和 RESET 两个键（依官方原理图）。

1. 按住 **BOOT** 不放
2. 短按一下 **RESET**
3. 松开 **BOOT**

正常情况 esptool 会自己复位进下载模式，这一步用不上。

## 4. 烧录

**方式一（推荐）：单文件合并包**

`merged.bin` 是本次同一构建合并出来的，raw 格式基址 0x0，已逐字节核对偏移 0x20000 处等于 `app.bin`。

```bash
python -m esptool --chip esp32s3 -b 460800 --before default_reset --after hard_reset write_flash --flash_mode dio --flash_freq 80m --flash_size keep 0x0 first-flash/merged.bin
```

**方式二：分件烧录**（合并包出问题时用，地址与方式一等价）

```bash
python -m esptool --chip esp32s3 -b 460800 --before default_reset --after hard_reset write_flash --flash_mode dio --flash_freq 80m --flash_size keep 0x0 first-flash/bootloader.bin 0x8000 first-flash/partition-table.bin 0xf000 first-flash/ota_data_initial.bin 0x20000 first-flash/app.bin
```

地址对照（来自本包 `first-flash/flash_args`）：

| 地址 | 文件 | 说明 |
|---|---|---|
| `0x0` | bootloader.bin | 引导程序 |
| `0x8000` | partition-table.bin | 分区表 |
| `0xf000` | ota_data_initial.bin | OTA 槽状态初值 |
| `0x20000` | app.bin | 应用（ota_0 槽） |

烧录参数：`--flash_mode dio --flash_freq 80m --flash_size keep`。

> `ota/app.bin` 是**给以后 Wi-Fi 更新用的**，空片第一次烧它不会启动。
> 反过来，`merged.bin` 也**不能**丢给 OTA 接口。

## 5. 看启动日志

```bash
python -m esptool version   # 确认工具在
```

日志走板子的 USB Serial/JTAG，用任意串口终端连 115200：

```bash
python -m serial.tools.miniterm COMx 115200
```

开机应看到（`board-info` 也可随时手敲）：

```
+++ board=esp32s3-zero-4mb app=0.1.0 idf=v5.5.4 built=...
+++ chip=ESP32-S3 rev=... cores=2 复位原因=上电
+++ flash实测=... 字节 构建假设=4194304 字节 分区终址=0x400000
+++ psram=... 容量=... 字节
+++ 内部堆 空闲=... 历史最低=... 最大连续块=...
+++ 运行槽=ota_0 槽状态=...
```

**这几行就是要回报的第一份实机证据。** 特别看两点：

- `flash实测` 若不等于 4194304 → 固件会打 `!!!` 报错，当前分区表作废，必须重算后重烧。
- `psram=无` → 说明这块板没有 PSRAM，2MB 的假设不成立，要记录下来。

## 6. 配网与登记（串口敲命令）

```
piano> wifi-set <你的SSID> <口令>
piano> dev-set https://<设备面主机名> <本设备密钥>
piano> ota-status
```

口令和密钥都**不回显、不进日志**。设备密钥由服务端 `/admin/devices` 登记时一次性返回。

> 服务器公网入口（D 项）尚未获授权部署，所以 `dev-set` 现在还没有可填的真实地址。
> 在那之前设备会一直显示"尚未登记服务器"，**这不是故障**，本地功能不受影响。

## 7. 出问题时怎么救

| 症状 | 处理 |
|---|---|
| 认不到端口 | 换数据线；手动进下载模式（第 3 步）；换 USB 口 |
| 烧录中途断 | 重新执行第 4 步。Flash 被写坏也能重烧，bootloader 在 0x0 会被覆盖重建 |
| 启动后不停重启 | 接串口看 `复位原因` 与 `!!!` 行。手动进下载模式后重烧 |
| 新版本 OTA 后网络坏了 | 串口敲 `ota-rollback`，然后按 RESET |
| 两个槽都坏 / bootloader 坏 | 只能走本步骤的 USB 重烧。**网络救不了砖**，这是设计边界不是缺陷 |

**不要做的事**：不要执行全片擦除（`erase_flash`）除非明确需要且你接受配网与设备密钥一起丢失；
不要烧任何 eFuse（本方案全程没有也不需要）。

## 8. 本步骤未验证的部分

以下都还没在真板子上跑过，属 PENDING_EVIDENCE：

- 实际能否枚举、能否进下载模式、能否烧进去
- 首次启动日志的真实内容
- 实际 Flash 与 PSRAM 容量
- Wi-Fi、HTTPS、OTA、回滚的任何一项

这份步骤是按本次构建的真实产物写的，但**没有任何一步在实机上执行过**。
