# Claude 接手：质检中断与 OTA 失败

日期：2026-09-12。项目：D:/ai-workspace/projects/piano-88-key-lights。此文件是本次接手状态，不是整机通过报告。用户现在要求交接，由 Claude 继续；ZCode 不再操作设备。未自动启动 Claude。

## 用户真正要的结果

优先修好正式质检：登录、选择设备、自由弹键/踩踏板、灯测试、人工观察、用户主动停止、保存与历史。禁止人为60秒等截止；3秒失联保护保留。固定定位每个琴键两灯、最多三键并保持，白键青色/黑键紫色，调亮度不换目标。手机横屏、平板横屏及竖屏不能遗漏，踏板要图形化。质检稳定后再接真实《乌鸦》设备本地判定、目标灯、键盘和瀑布流。

用户多次要求“继续排查、修问题”，不接受每做一项诊断或局部按钮修复就停下总结。连续做到实证闭合或明确的真正阻塞，不承诺后台开发。

## 交接时状态（必须重新现场查询）

- 最后设备版本0.1.15，boot_id=0ed0950b637a71fa，mode=off，active=false，interrupted=true，USB input_connected=false。联网仍有新快照；没有真实新boot。
- 用户问过“我重启一下管用吗”，只得到重启建议；**用户尚未确认已重启**。不要假定重启已发生，不自行再发reboot。
- USB Host运行时电脑没有串口是可能的正常形态，不能据此要求用户重新接线或断定设备坏。
- 0.1.16已构建、签名、注册和批准，但三次OTA请求后仍未确认安装。不是“尚未发布”。
- 设备日志已远程设置warn，回执done；log_pending从64降至4，累计log_dropped约3110。日志级别重启后是否重置未验证。
- 本轮无质检start/点灯；无降级TLS、签名、安全租约；诊断网关配置已恢复；临时测试令牌已撤销；没有仍运行的诊断任务。

## 已完成修改与部署

### 0.1.16相关（此前会话已做，本轮不可当全新工作重来）

firmware/experimental/quality_check.c/.h：取消30分钟质检和60秒灯截止；保留3秒租约；QUALITY_LOCATE支持1–3个唯一MIDI21–108目标，每键两LED，白键青/黑键紫，亮度1–12。quality_report.c/.h添加supports_locate及live_input，main/quality_link.c/.h解析目标，main/piano_input.c分流。

server/app/quality_api.py、quality_service.py：targets严格校验、supports_locate门控、命令转发。
server/quality.mjs、quality.css：固定定位控件、黑白键真实叠放、亮度保存。
这些本地设备逻辑测试曾通过，但固定定位真实灯未验收。

### 本轮实际新增的两个网页修复（已部署）

1. server/quality.mjs render：灯模式、颜色、亮度和定位要求live/mine/device_confirmed/active且未中断、USB不是false。避免设备未开始或已中断时按钮仍可用。
2. send catch：续租网络错误且无业务error.code、无status或status>=500时保留原session供下次续租；明确会话/租约拒绝仍丢session，不自动start。

测试：`node --test server/tests/quality-ui.test.mjs`，18/18通过。新增原会话瞬断重试和失效停止测试；原两个“拥有会话即启用灯”的fixture已改为设备确认active。仅DOM桩测试，不是GUI或真琴验收。注意继续审查错误类型和异步竞态，不把绿色单测当整机修复。

线上quality.mjs SHA256：d74bb74b79acda9bf47533ba4a661fc1e9ca08e8de15dcf79ea539520c6a446c。
部署脚本：.tmp/deploy_quality_gate.py、deploy_quality_renew.py（一次性，不能盲重跑）。备份：远端/home/opc/piano-build/zcode-dev-20260909/.tmp/quality-before-control-gate.mjs、quality-before-renew-retry.mjs。只替换静态文件，未重启服务。

## OTA证据与重要纠错

0.1.16镜像：.tmp/quality-026-signed/piano-net-min.bin
SHA256=ef72bf8d9dbd9d332fb2b1061b7ccf7f92638ea6622efb68c1b48fd1f2eac05f
size=1052672；内部app descriptor版本已直接读字节确认0.1.16。
manifest：同目录manifest.json，release_sequence=14，security_epoch=1；上版0.1.15为sequence13。
公钥指纹SHA256=58f79fdaec72c9bede9da4406af1d1f5350903edfbe6da0b097a9010dee84b26。
build-record SHA256=e90a95adfd14831596a28335e6bf11ff069b778ccecb8f6e44d3b5b66694a6ba。
verification.json里的ota_published=false是签名阶段遗留，**现已发布，此字段过时**。
远端产物：/srv/piano-backend/artifacts/0.1.16/app.bin和manifests/pf0f5bd7685dc.json。

三次命令：
- hYl9YVjFtwlvYdWqy1D8Sw：首次；ACK done，未切版本。
- _4_Wv8HyR4sEPqI-v9Jixw：降噪后诊断重试；ACK done，未切版本。
- yJ5_U0XBECOzydjciJZuvQ：带网关记录的重试；网关看到ACK请求成功和下载请求，最终仍0.1.15。
不要再无证据反复发命令，不要改写已批准的产物/manifest或盲目提高sequence。

**实际传输证据**：.tmp/ota-origin-measurement.txt
- 1789202016.097：GET清单200，722字节，源站约5ms。
- 1789202020.155：GET /api/v1/device/update/image/0.1.16，200，1052672字节，源站0.452秒。
- 源站发送全字节不等于设备收全/写完/验签成功。
- .tmp/verify_public_026.py独立比较公网和loopback下载，均长度1052672、同正确SHA256；Content-Length正确，无Content-Encoding/Transfer-Encoding，CF-Cache-Status=DYNAMIC。此脚本曾创建90秒临时设备token并finally删除；不要输出凭据。

纠正此前错误结论：
- ACK done只表示ota_update_request被接受，不是OTA完成。见firmware/main/cloud_client.c约402–449。
- 音乐服务不是OTA入口。后端uvicorn和piano站点nginx均关闭普通access log，空日志不能证明未请求。
- 实际已证明设备进入清单和镜像请求；不是“没进入下载链路”。
- 未证实sequence14已消耗；没有理由宣布一定防重放失败。

下一层要检查：firmware/main/ota_update.c约45–114。大量return/goto done不打印err，包括Content-Length、read<=0、complete_data_received、分区读回hash、descriptor版本、NVS写入等。只有esp_ota_end/set_boot失败打印OTA_ATTEMPT_CONSUMED。manifest_verify.c的manifest_check_image在esp_ota_end前读分区校验。需要针对真实ESP-IDF5.5.4语义判断，不能凭猜测选某一分支当根因。尚无设备端精确失败阶段，新增诊断固件自身又受OTA失败限制，恢复路径须论证。

## 质检中断证据

真实设备日志两次：network_lease_expired，command=1和2；上传ts1789200107/1789200110。同步4452ms、lease_before2092、lease_after0。其他HTTP分段最大headers8280ms，open约2ms、write3ms。

注意logs.ts是**上传时间**，line里的W(运行毫秒)才是发生时间。用最新心跳last_seen-uptime_s估计boot时间对齐；不能直接把上传窗口当故障窗口。

.tmp/qc-origin-measurement.txt：35秒69次真实后台同步，全部200，源站5–8ms，约500ms间隔。只能证明该窗口正常，未和8秒慢请求同窗，不足以判定所有延迟均在公网。
临时测量脚本.tmp/measure_quality_origin.py与measure_ota_origin.py已执行完并finally恢复/etc/nginx/conf.d/piano-origin.conf；nginx -t通过。记录不含token/正文。

降噪前普通MIDI/状态每5秒及证书提示挤占日志，已通过set_log_level warn改善。不能把降噪等同网络问题解决。

## 本地与服务器入口

- 本工程不是Git仓库，不要擅自初始化/提交。根AGENTS.md未找到；用户全局规则仍适用。
- SSH已配置：arm-free。
- 正式页面：https://piano.ddou427.me/music-ui/
- 服务piano-music：/opt/piano-music/server，127.0.0.1:19317。
- 服务piano-backend：/opt/piano-backend/server，127.0.0.1:9310。
- 后端数据库：/var/lib/piano-backend/data/piano.sqlite3。可URI mode=ro只查指定设备、时间和关键字。
- 网关：/etc/nginx/conf.d/piano-origin.conf。保留AOP双向认证、TLS、限流，不能为了修延迟删安全配置。
- .tmp/observe_usb_status.py：受控音乐账号登录读取设备状态，finally登出；不控制设备。
- .tmp/inspect_ota_command_026.py、inspect_ota_logs_026.py：只读管理查询，但输出应限目标记录，不堆历史。
- .tmp/publish_quality_026.py、retry_026_diagnostic.py、retry_026_observed.py是**有写操作**的已执行脚本；禁止当查询脚本重跑。
- 签名/串口环境：C:/Users/Benqi/AppData/Local/PianoLights/signing-venv/Scripts/python.exe；系统Python没有serial模块。该环境list_ports最后显示no ports found，不是必须恢复串口才能做所有排查。
- 凭据/私钥由现有受控脚本按需使用；不Read私钥/密码全文、不复制到对话或交接，不上传私钥。

## Claude接手顺序与停止条件

1. 读本文件后查询当前boot/版本/USB/会话和OTA命令状态；用户可能随后自己重启，重启前历史不得覆盖新状态。
2. 先审查OTA静默退出链路，结合真实IDF实现、传输证据选择最小充分验证。不要从重新构建签名或盲重发开始；不得用ACK宣称成功。
3. 继续质检慢同步定位：设备事件时间与同窗源站耗时对齐，区分Wi-Fi/TLS/公网/后端；不要重复拿健康窗口证明故障原因。
4. 必要代码修改保留已有修复及安全边界，跑针对性失败路径回归。正式网页还需GUI回归（现有18项只是DOM桩）。
5. 真琴USB恢复后用正式页面验证持续质检、主动停止、保存历史、固定定位和亮度。人工灯位/颜色只能由用户目测确认；测试无固定用户截止，不靠脚本限时结束。
6. 只有版本0.1.16或后续批准版、新boot、有效OTA槽/自检、supports_locate和USB等真实证据完整，才宣布安装成功。整机/整曲验收不能靠局部通过替代。

## 不得改变的边界

3秒安全租约；不自动复活中断会话；TLS/签名/防重放；每色最高12/255；MIDI21–108、176逻辑灯、高音108=>LED0/1、低音21=>174/175；288物理输出尾部清零。用户提过剪至176+6，但未确认剪完，不能假定182物理长度。外部5V与电脑USB不得无隔离并联；改线焊接先全断电。历史注释和既有用户数据不删。

既有详细产品计划：.zcode/plans/plan-sess_be5a215a-0da2-436c-9209-c2d8e09f95e1.md。旧.ai/sessions/active.md历史段包含0.1.13及更早状态，不能当当前版本。不要把本项目生搬成imxrt工程，不建立scm.h或充电协议tag。
