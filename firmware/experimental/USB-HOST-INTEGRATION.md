# USB MIDI Host 实验适配器

此目录尚未接入生产 main，板上仍为0.1.2。不要把主机替身测试或隔离构建当成B321实测。

## 调用约束

- `midi_host_input_t` 必须初始清零，整个生命周期由一个任务拥有；start/poll/stop和输入回调不得并发或重入。
- start申请内部USB PHY。调用前必须关闭USB Serial/JTAG控制台并确认实际VBUS供电线路，软件无法提供电气隔离。Wi-Fi日志可沿用原日志环；UART0仅作为可选恢复通道。
- 每轮调用poll，事件处理为非阻塞。循环必须适当让出CPU；具体周期、堆栈和USB/Wi-Fi组合延迟尚未测量。
- connected只宣告新输入epoch，不证明物理键全部释放。input回调同步消费或复制事件，不能保留指针。返回false会隔离当前输入。interrupted必须立即暂停练习并请求本地清灯，不能等网络ACK。
- 时间戳为该批USB消息被主机处理的设备时间，不是琴内部每个按键的原始时间，不能宣称精确节奏评分。
- stop返回NOT_FINISHED时继续poll和stop，直到成功。遇到其他回收错误也保留host和缓冲，不得直接释放或重置结构体；尚未实现超时后硬件恢复。
- 当前只接受full-speed MIDI1.0、alt0、一个Bulk IN端点，端点MPS不超过64且4字节对齐。其他设备拒绝；尚未完整验证类专用jack关联或MIDI2.0，不宣称通用类驱动认证。
- 一次只处理一个设备。不支持连接多个候选后自动择优；重新插入才能重新尝试。异常批次整体拒绝，消费者在部分消费后拒绝时收到interrupted，必须使整次输入基线失效。

## 现有证据

- `midi_host_descriptor_test.c`：描述符截断、长度错误、错误版本/协议/方向/类型/包长拒绝。
- `midi_host_batch_test.c`：按键/踏板批次、截断、容量不足和坏包整批拒绝。
- `.tmp/midi_host_lifecycle_test.c` + `.tmp/host_stub_usb.h`：真实适配器源码、USB API替身。连续收包、拔插等待回调、再次接入epoch、非MIDI拒绝、坏包、分配/提交/注册失败及清理通过。并非真实USB控制器/中断压力测试。
- 固定ESP-IDF v5.5.4编译数据库下三个对象编译通过。隔离完整链接入口 `.tmp/build_host_isolated.py`；ARM `.tmp/usb-host-link-20260910/build.log` 完整构建exit0。最终ELF的nm确认midi_host_input_start/poll/stop、usb_host_install和usb_host_transfer_submit均实际链接，非仅对象存在。隔离main不启动Host，生成物不是发布镜像，不能拿来签发或刷板。

## 未闭合

真实琴描述符/NoteOff/CC64、可靠物理释放基线、main任务接入、全88灯映射与限流、曲谱传输和设备状态上报、Wi-Fi/USB/灯组合资源、OTA发布及回滚验收。
