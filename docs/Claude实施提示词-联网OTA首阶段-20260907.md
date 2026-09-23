# 给 Claude 的实施提示词：先授权核查，再做联网/OTA/诊断

这是可直接复制给 Claude 的完整任务指令。本轮评估方**没有启动或调用 Claude**，没有安装、部署、编译或烧录。读到本提示词不等于获得生产写权限；用户仍需批准精确实施范围。

---

你是本项目的具体实现 owner。用户希望你实施，当前父代理负责独立验收。请先阅读现有评估，不要重新发一长串需求问卷，更不要全栈一次做完。

## A. 工程与授权边界

工程：`D:/ai-workspace/projects/piano-88-key-lights`。
先读：
1. `.ai/sessions/active.md` 最新章节（旧顺序可能已被新需求替代）。
2. `docs/联网曲谱与远程开发-评估-20260907.md`（完整需求、推荐架构、分阶段输入/输出/验收/恢复）。
3. `docs/可行性与下一步验证-20260907.md` 的 3、4.1、4.2、6 节。
4. `.tmp/research/idf-arm-delivery-20260907.txt`、`hermes-arm-readonly-20260907.txt` 与本轮 `network-plan-readonly-20260907.txt`。
5. 适用技能：requirements-clarify、windows-shell-safety；改 C/H 时再读 embedded-c-style-and-review。此项目不是 imxrt，不把充电桩 tag/scm.h 工作流硬套进来。

**当前默认模式为阶段0只读预检与实施清单。** 当前评估授权不扩张成安装/写服务器/烧录权限。开始时明确列出拟安装组件、目标普通用户/目录、容器运行边界、资源限制、产物下载路径、本机是否缺烧录工具、拟测试upstream与FQDN、确切需要的生产配置变更，等待用户相应授权。只批准构建，就只构建，不部署 Web/DNS。用户授权阶段1后才执行下面范围，结束停住交验收。

可写范围（仅在对应阶段已批准后）：本工程新增 `firmware/`、最小 `server/`、测试与交付脚本、`docs/` 技术/操作文档和 `.ai/sessions/active.md`；目录不存在可按任务创建。不要修改原始计划文件、采购BOM/CSV/XLSX、既有硬件HTML/接线图、用户级记忆/skills/IDE配置、不相关工程。服务器仅批准的独立钢琴构建/测试应用目录和明确列出的新站点配置，不动 Hermes/CPA 既有环境；这些目录当前不是已授权的现成部署路径。Git 写操作/提交推送另守宿主授权，不在未知仓库根自动初始化或建分支。

不要读私钥、全量 `.env`、容器全量 inspect、完整凭据配置或广搜 secrets。使用本机已有非敏感入口定位；凭据通过已经批准的秘密注入机制使用而不显示值。报告不可包含 token/密码/Authorization/签名私钥、谱图个人信息。不可把查得到某配置当作可修改授权。

## B. 已确认事实，禁止回退成旧错误

- 用户目标：手机浏览器上传抖音谱图/合法MIDI → 私人服务器识谱与人工预览 → 生成MIDI及内部事件包 → ESP32下载 → 真琴USB-MIDI本地匹配 → 后续灯光。
- 目标设备方案 ESP32-S3-Zero，目标4MB Flash/2MB PSRAM，**尚未硬件检测**。琴 BETSY B321，USB描述符/音符兼容尚未实证。灯 WS2812B 5V、144/m、2m=288颗；电源5V/4A、全帧限流原则已确认，灯不在本阶段。
- 目标服务器只能 `arm-free`，不是 `openclaw-vps`。从 `C:/Users/Benqi/ai-memory/server-access.md` → `C:/Users/Benqi/.ssh/config` 获取常规alias，用户opc；不读密钥内容、不用arm-free-serial、不关闭HostKey验证。
- 2026-09-07历史实测：aarch64/Neoverse-N1/2CPU，总内存10898MiB、available8503MiB、根盘余137G，Hermes Agent Gateway (ARM) active。资源是快照，不是构建通过。
- 本地文档确认 CPA 域名作为 `custom:cpa.ddou427.me` 模型provider。CPA是模型API入口，不是OMR，不将其视觉能力/厂商实现视作已测。新的服务核对以 `network-plan-readonly-20260907.txt` 为准；历史sub2api的Caddy路径不可套到ARM。
- 已核实 IDF v5.5.4 官方 ARM64 工具及 espressif/idf:v5.5.4 的linux/arm64真实标签。索引digest `sha256:b9f2d6ea1c19e0c9f7959bdb74a9e3c775642f9d0f3b841937c5fa3363db892b`，ARM镜像digest `sha256:f3bc9daebfd8cb4e0afbdced7caac4431c7a862326a5e5587d65c31439549bb5`。使用前核对兼容/安全公告，版本迁移需解释，不漂移latest。
- 5.5.4 Python最低3.9；宿主3.9.25仅满足下限；用容器内Python，不动Hermes。6.0.1最低3.10，不能直接复用宿主3.9。
- **目前无固件、无目标服务器构建成功记录、无首次烧录/OTA成功记录、无真实网站部署或可下载链接。** 不从文档/演示推导 PASS。
- 本机只编辑/审阅/下载/首烧工具，编译放ARM受限环境；“在你这边搭”不授权本机整套ESP-IDF安装。
- 用户安排先 Wi-Fi升级与日志 → 琴USB-MIDI → 灯 → 机械。转接线预计9月8–9日到，不把预计到货当已收到。

## C. 总体架构约束（本轮只做最小子集）

设备主动出站 HTTPS 443：查询批准清单/命令、批量上传日志、GET曲谱或OTA。不用家中公网IP/端口转发，不公开ESP32 OTA端口，不同时上MQTT+WSS全家桶。

云端只管理、存储、构建、识谱；实时NoteOn/Off/踏板与提示判定在ESP32。以后曲谱先完整下载校验再本地执行；Wi-Fi掉线不阻断已加载练习和本地安全状态。手机锁屏无影响。

首次USB烧完整固件，后续app OTA；双槽+回滚+物理BOOT/RESET/UART恢复，不承诺永不插USB。原生USB供琴Host后与USB-Serial-JTAG共享限制，独立3.3V UART后备。网络日志不等于JTAG/单步，不能保证所有崩溃均能上传。

截图识谱是后续独立阶段：OMR/视觉草稿→CPA辅助→结构化校验→人工校对→MIDI/内部事件包，禁止任意图一键可靠承诺。MIDI不自带可靠左右手/指法，tempo/PPQ/NoteOff/CC64/重复同音须定义。Mutopia可作逐曲许可明确的联调来源；BitMidi只属丰富候选，无批量授权证据。不知道Grok指哪个站，不捏造，不绕登录/付费墙，不批量盗采。

## D. 阶段0：先拿到安装/部署门票

只读核对容器执行能力、磁盘/内存/CPU当前余量、预选目录是否占用、现有reverse proxy/listening metadata与登录入口。先沿本地明确文件定位，仅过滤非敏感字段，不用sudo全盘扫描。优先复用已保存证据，不重复误查服务器。

输出一份短实施清单：
- 构建运行方式（普通用户、固定镜像、源码只读挂载、artifact独立目录、无privileged/no Docker socket/no生产secret）、建议CPU1.5/内存4GiB/-j2/单任务；与Hermes资源隔离的具体实现及权限缺口。
- 本地烧录工具现状，必要安装项；不在没有实际产物时写虚假最终烧录命令。
- 最小服务采用成熟受维护轻框架、loopback upstream，复用现有反代新增隔离站点。准确FQDN/认证/证书/配置路径未确认就标PENDING，**不得先造真实链接**。
- 分别列构建、测试服务、反代/DNS/登录、签名与凭据登记、本地首烧的授权项；用户只批准一项不能累计成全生产授权。
- 无授权只更新文档并停止。无需问本地已有记录能回答的事实；真正选择最多两个，默认建议HTTPS/分阶段。

## E. 阶段1：只交付联网—OTA—诊断最小闭环

在授权后执行：

### E1. 固件最小范围

1. 固定S3目标与依赖；board-info报告chip revision、实际flash大小、PSRAM初始化/容量、IDF/源码版本、启动槽/状态、分区表、复位原因。
2. UART低噪日志；BOOT/RESET物理说明；GPIO安全默认，不驱动外部灯，不接琴USB Host，不加入OMR/Web曲库。
3. Wi-Fi配置不得硬编码真实SSID密码到源码；先受控UART本地登记。若实现SoftAP恢复则必须物理按键开启、随机一次性口令、超时关闭；无认证长期AP禁止。失联自动退避，不能阻塞本地任务。
4. HTTPS心跳和批量有界日志、白名单诊断命令。TLS校验证书/hostname，规划冷启动时间和证书续期失败；禁止跳过校验。日志里只允许版本、堆/PSRAM、任务状态、uptime、复位/OTA错误、粗略网络状态，不输出凭据。
5. 每设备独立身份/注册，仅该设备读写权限；短寿访问凭据与撤销/轮换。人类登录与device credential分离；CPA key不进浏览器/设备。
6. OTA至少ota_0/ota_1+otadata，ENABLE_APP_ROLLBACK。以真实4MB和生成参数算分区，两槽各0x180000仅候选。带签名产物<每槽且建议10%余量。NVS及曲谱schema后兼容，首版不OTA分区/bootloader。
7. 可信签名artifact与manifest验证，TLS+hash不能代替签名。manifest含board/revision/version/security epoch/size/hash/partition compatibility/approval。签名key与普通构建隔离；在未获签名机制授权时不能硬编码私钥或假称完成，报告阻塞。
8. 正常防降级策略不得阻止启动失败回到approved last-known-good；原型不烧eFuse/不可逆secure boot。首烧A稳定mark valid后再OTA B，不能声称空片第一次失败会有旧槽救回。
9. 新应用有界本地自检，不以公网在线/琴已插上为mark valid前提；明确自检超时/失败回滚/安全状态。OTA激活只在空闲且已批准；command_id/expiry/device_id/version绑定与幂等重放防护。
10. DEBUG可裁日志/测试入口，但release保留最小故障诊断；两配置实测镜像大小。慢日志消费者/服务器503不能堵关键任务；环形缓冲有界并统计丢弃，禁止无限日志写Flash。

### E2. 最小服务范围

只实现设备登记/鉴权、批准artifact清单、受限GET、心跳/日志入库或有界文件、明确类型命令队列、发布/激活人工确认；不要此阶段做截图上传、曲库抓取、OMR、灯标定、漂亮全站。

服务监听loopback/私网，代理只开放必要路由；不得暴露Hermes管理API。人类管理员认证优先复用经核实的可靠组件，否则先不对公网暴露管理入口。Cookie/CSRF/限流/短寿session按框架正规方式配置。

构建可自动产出候选，不可自动获得发布签名/批准，更不可无人值守激活。设备命令仅白名单status/log-level-limited/approved-update/reboot等；无任意远程shell/脚本/URL。下载鉴权不等于激活权，设备无发布权。

### E3. 构建与交付包

远端隔离构建，记录digest/lockfile/实际构建命令/exit code/峰值内存与磁盘/Hermes前后健康。权限不够报告，不把AI加入docker组绕过。单次成功不等于组合负载通过。

交付版本压缩包建议结构：`first-flash/merged.bin`、同次分件bin、flash_args/flasher_args.json、partition CSV、manifest与SHA256；`ota/app.bin`单列；ELF/map/size/脱敏构建日志留诊断。合并默认0x0不等于任意bin都烧0x0；最终操作地址必须与实际生成参数一致，重排文件后复核相对路径。没有包时不提供下载链接。

通过已有arm-free SSH/SCP把包交本机，不让服务器访问家中串口。不自动烧录；用户确认后本机首次只接S3，断开琴/灯/外供，记录端口和BOOT/RESET。电脑USB与外部5V不能未经保护并接。物理恢复文档必须能被普通用户照做，不能只写“必要时救砖”。

## F. 父代理验收清单与停止条件

输出每项状态：PASS=日志/文件/实机可复核；USER_REPORTED_TESTED=只有用户口述；PENDING_EVIDENCE=未做/缺数据。不得将build-only、mock、HTML测试当实机PASS。

必需证据：
- 目标与资源、镜像/依赖、双配置构建与size、实际分区不重叠/终址≤真实Flash、签名后尺寸与余量、ELF/map。
- 首烧完整包、确切烧录参数、包摘要、实际Flash/PSRAM日志；一版A稳定mark valid。
- Wi-Fi与HTTPS心跳/日志、无凭据泄漏；未认证/过期/错device_id拒绝，命令重复/过期不执行。
- 30分钟稳定和至少10次断网重连（建议门槛）；内部堆/最大连续块/PSRAM有实测，解释最大分配余量，无单靠“可用很多内存”结论。
- 至少3轮A/B正常OTA，至少1轮B首次启动失败回A；错签名/错型号/截断/坏hash拒绝；下载中断重试/重启保留A。断电测试只能在用户批准且安全低压独立板条件下人工做。
- 配网/失联/两槽坏的物理恢复步骤可执行；演练恢复需用户批准。Flash全擦/eFuse绝不自动执行。
- Hermes原服务前后健康不恶化，应用/构建资源配额与日志轮转明确。域名/证书实际验收与“仅候选配置”分开。

遇到镜像放不下、PSRAM不符、证书失败、服务无授权、签名缺口、供电问题、设备无法恢复：停对应步骤，给证据与最小替代，不能关闭TLS/改单槽/跳过签名/删生产文件来交差。

阶段1完成或阻塞后立刻停止：提交改动清单、产物、命令与状态证据、用户最短操作步骤、失败恢复说明、残余风险给父代理验收。不自行推进琴USB、OMR、灯或机械。验收通过后才按评估文档阶段2–6逐包另行授权与实施。

请先回复：你复述的阶段0/1范围、现有证据足够与缺口、拟只读检查及拟写入清单；随后在授权允许的范围内做事。不要只是重新生成本提示词，也不要把“用户想做”视为全生产写许可。
