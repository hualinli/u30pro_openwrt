# F50 Pro（MU3356）首轮调查与试启动

日期：2026-11-05。参考为本机 `F50ProV1.0.0B22` / Android 15 /
`20260321.130936`，不是 U30 Pro 的 MU5358 资料。
本页是适配证据记录，不表示已经提供正式 F50 Pro 安装包。

## 2026-11-05：去除多余的独立 DTB 同步与备份

首个完整安装包在 backup 阶段报 Unsupported backup partition：F50 Pro
备份清单新增独立 dtb_a/b，底层传输并未允许该请求。初步准备补传输入口后，
用户指出 U30 Pro 并不需要此项，进一步核对确认该项增加本身没有依据：
本机 F50ProV1.0.0B22 原始 dtb_a/b 各 8 MiB，全部为零；vendor_boot_a/b
分别包含 200163/200069 字节的 DTB。原生三镜像适配器保留的是本机
vendor_boot 中的 DTB，这也是当前成功试启动使用的来源。

因此删除 F50 Pro 特加的独立 DTB 必需检查、BSP 同步、GUI/CLI 备份和
缓存备份映射，保留原有 BSP 五件及 boot/vendor_boot/init_boot/DTBO 的
原生事务。未放宽传输白名单，没有新增两套兜底逻辑。未知其他批次的独立
分区用途不由这份样本推断；不因存在同名分区就额外写入。
新增测试直接从 F50 Pro Adapter.backup 走真实备份校验、dd/pull、哈希、
进度和清理路径，另在冻结后端覆盖首次备份，不能只测试缓存复用。
84 项源码回归中 83 项通过、1 项因以 root 运行而跳过；三端安装器重新构建并
校验来源。新完整包的实际 Windows 冻结后端通过首次完整备份、二进制传输、
缓存复用、恢复和诊断检查，全程为模拟传输，没有操作设备。
原冻结恢复测试的 SSH mock 缺少现有 set_keepalive 接口，补齐 mock 后通过，
未为测试修改生产 SSH 行为。记录位于
`out/build-logs/20261105-082443-f50pro-fresh-backup-frozen-final-10406/`。

## SIM 组合必须先区分型号，再区分板号

从本机 `/system/priv-app/ZteWebServerPlus/ZteWebServerPlus.apk` 提取
`BoardIdConfigEnum`，并从 `/system/framework/vendor-telephony-common.jar`
提取 `com.android.vts.VendorSubInfoUpdater`。完整摘要与结构化组合记录在
[`devices/f50pro/board-topology.json`](../devices/f50pro/board-topology.json)。
摘要只用于追溯原始证据，不是固件版本加载白名单。

| MU3356 board_id | 内置卡 | 插拔卡 | 原厂位置 ID |
| --- | --- | --- | --- |
| 0 | 3 | 0 | 0、1、2 |
| 1 | 2 | 0 | 0、1 |
| 2 | 2 | 0 | 0、2 |
| 3 | 2 | 2 | 0、2、3、4 |
| 4 | 2 | 2 | 0、1、3、4 |
| 5 | 0 | 2 | 3、4 |
| 6（上游用户实机反馈） | 2 | 2 | 0、2、3、4 |
| 1000（测试配置） | 1 | 2 | 0、3、4 |

板号 6 按板号 3 的布线自动识别。依据是上游报告中板号 6 实机采用
「两内置、两插拔，内置 1 和 3」布局后可用。该机的原厂固件版本未知，
本分支的实机仍为板号 4。[上游布线记录](https://github.com/kanoqwq/u30pro_openwrt/commit/67b3e605945a0d2c67f664e6fd2815ef3693318e)

本机为 **MU3356 / board_id=4：两内置卡＋两插拔卡**。
MU5358 的 board_id=4 则是三内置卡＋一插拔卡；编号相同不代表接线相同。
现有 `u30pro-card.sh` 明确只处理 MU5358 系列，不能直接用于 MU3356。
界面应展示内置／插拔位置，不按实际运营商过滤卡位：用户可能更换内置卡，
或者把内置卡位置改成插槽。四个物理位置仍只复用两个逻辑协议栈。

`handleTwoEsimAndTwoPsimBootAction()` 与
`readSelectSlot1SimForMU3356()` 核实了板号 3/4 的路由：

| 位置 | 逻辑栈 | 原厂模块参数 | 参数值 |
| --- | --- | --- | --- |
| 内置 0 | 0 | gpio_sim_ctrl_psim | 1 |
| 内置 1（板号 4）／内置 2（板号 3） | 1 | gpio_sim_ctrl | 1 |
| 外置 SIM 2，原始位置 3 | 0 | gpio_sim_ctrl_psim | 0 |
| 外置 SIM 1，原始位置 4 | 1 | gpio_sim_ctrl | 0 |

这些是 **Android 原厂参数值**，不能当成当前 U30 Pro 驱动归一化后的
`psim_select` / `chip_select` 值。原厂模块反汇编确认参数 setter 直接调用
`gpiod_set_value_cansleep()`；`gpio_sim_ctrl` getter 的第一位是检测输入，
第二位才是选择输出，不能把两位均视为选择器。
原厂 `dealWithTwoPsimSwitch()` 还明确把位置 3/4 对应到逻辑栈 0/1。
1000 号只有 APK 能力证据，不能凭列表推定其启动和切换接线已验证。

### 外置卡编号交叉已确认

同一份 B22 APK 的 `ElfDeviceManager.needReversePsimMapping()` 对
MU3356 的双插、两贴两插、一贴两插型号返回 true；U30 Pro 不走此条件。
`SimCardModule.smartLifeSlotToRealSlot()` 把对外的外置 SIM 1（运营商类型码
11）映射到原始位置 **4**，外置 SIM 2（类型码 12）映射到 **3**；
`realSlotToSmartLifeSlot()` 的逆变换也一致。不能把原始编号 3/4 直接
顺序命名成外置 SIM 1/2。

| 原厂对外名称 | 原始卡位 | 逻辑 SIM（phoneId） | IMEI |
| --- | --- | --- | --- |
| 内置 SIM 1（本机板号 4） | 0 | SIM1（0） | IMEI1 |
| 内置 SIM 2（本机板号 4） | 1 | SIM2（1） | IMEI2 |
| 外置 SIM 1 | 4 | SIM2（1） | IMEI2 |
| 外置 SIM 2 | 3 | SIM1（0） | IMEI1 |

IMEI 查询由 `ElfDeviceManager.getImei(int, boolean)` 直接按逻辑 phoneId
调用 `TelephonyManager.getImei()`，没有再交换两组 IMEI。
这是本机原厂软件中的明确编号策略，尚不证明每个 PCB 的机身印字；
修正界面命名时应保持已经核实的 GPIO／逻辑栈路由，不能再交换一次。
运行代码保持原始路由 ID；网页外置卡名称按原厂转换显示：原始 4 为外置
SIM1，原始 3 为外置 SIM2，不反转 GPIO 或 AT 逻辑卡编号。

正式接入需要 MU3356 独立拓扑及 GPIO 启动策略，复用中央 AT owner、
SPACTCARD 选卡、射频互斥、配置回放和失败恢复；不另起抢占 AT 的服务。
原 MU5358 的表和启动选择方向保持独立。未知板号不能回落成 MU5358 表。

## 首轮试启动已完成

用户授权试启动并要求同步对侧 BSP。本机当时 Android 在 A，故 Linux
试验使用 B；这是实测状态，不是固定槽位规则。

1. 按分区读取并 SHA-256 核对两槽 boot、vendor_boot、init_boot、dtb、
   dtbo、uboot、sml、teecfg、trustos、vbmeta 与 misc 控制区备份。
2. 把本机 A 的 BSP 同步到 B 并回读核验，使用本机 DT 与 bootconfig
   重新绑定试验启动容器，没有刷入别台 U30 Pro 的 DT。
3. 重用已发布 U30 Pro 6.12.94 内核和 rootfs；rootfs 在 RAM 中展开。
   提前恢复 Android 下次启动选择，设置块设备只读，NV 通知仅应答，
   `--writeback=off`；没有缩容、修改 GPT、写入 NV／IMEI。
4. RAM 系统中禁用屏幕、电池记录等明确不适用于本机的服务。该临时隔离
   只用于此次调查，不等于已经完成生产配置的无屏／无电池支持。

结果：

- 完整 OpenWrt、USB NCM 管理网络、SSH 和 Wi-Fi AP 启动成功。
- SDIO 实际为 SDR104 / 208 MHz；AIC8800D80X2 固件与现有 U30 Pro 包
  中的七个文件逐项一致，基带装载 XML 也一致。
- CP 固件能够启动到 `Modem Alive`，随后在射频初始化期间多次出现
  `T_P_ATC ... mnphone_api.c` 断言；**尚未验证蜂窝联网成功**。
  错用 MU5358 拓扑是已确认的适配缺口，但没有证据证明它就是断言原因。
- Type-C 角色策略及部分温度传感器还有兼容缺口，不能仅因 USB 管理
  通道可用就判定全部电源／OTG 功能已经适配。
- 正常重启已回到 Android A，实际确认 boot_completed、root 和 ADB 可用。

本机没有物理电池，但原厂仍返回 `present=1`、`capacity=50` 和
`Charging`。生产配置必须显式声明无电池，不能仅按 power_supply 节点
存在判断。同时应保留 USB 供电／充电芯片相关依赖，不能一并删除。

本轮原始备份、反编译结果、镜像清单和日志保存在
`work/f50pro-stock-reference/`；不收入包含设备身份、NV 或整机镜像的文件，
也不把这些调查缓存作为正式编译输入。

## 独立产品接入（2026-11-05，历史记录）

当前分支已于 2026-11-09 改为 F50 Pro 专用，唯一默认构建入口为
`--profiles f50pro-6.12`。下述双产品说明仅记录当时实现，现状见
[F50PRO-SLIM.zh-CN.md](F50PRO-SLIM.zh-CN.md)。

`devices/f50pro/profile.json` 是无屏、无电池的独立产品入口。
构建选择 `--profiles f50pro-6.12`，原 U30 Pro 仍使用默认的
`--profiles u30pro-6.12`。两款共享 UMS9632 内核、运行库和现有 AT owner，
按顺序复用受锁定的根 staging；没有复制另一套内核／根文件系统缓存。

- `/etc/mu300/platform=u30pro` 表示已有平台 ABI，不表示产品是 U30 Pro；
  `/etc/mu300/model`、发布元数据和安装器 manifest 单独标明产品。
- MU3356 使用独立卡位表和原厂 GPIO 启动方向；原 MU5358 的映射不变。
  Android 安装导入已核实的原厂物理卡位，生成首次配置；不会覆盖已有
  OpenWrt 卡位选择。固定接线型号只切数据卡，不额外切 GPIO／循环射频。
- 启动容器仍动态绑定本机 boot/vendor_boot/init_boot 模板、DT 和槽位。
  本机 DTB 随 vendor_boot 保留，不额外备份或同步独立 dtb_a/b 分区；
  与 U30 Pro 使用相同的原生容器处理方式。
  型号参数放入 vendor_boot 命令行，保留 canonical boot 的既有识别格式。
- F50 Pro 不启动屏幕、电池历史和充电上限服务，并禁止虚拟电池信息
  进入看板；保留 USB 控制器及供电相关依赖。GPIO LED 驱动只在 F50 Pro
  加载，灯状态由已有注册和无线事件驱动，不增加 AT 轮询。
- 安装器产品识别、更新、OTA、恢复与卸载均使用同一原生启动适配器，
  同时校验产品身份。型号码不匹配仍保留现有输入 yes 的明确确认流程。

已完成内核编译和离线卡位、启动链、安装器、目标根文件系统检查。
这些结果不代表 F50 Pro 新卡位初始化、基带联网、指示灯、OTG、按键
或 NFC 已经实机验收。首轮 CP 断言仍需用新配置重新验证；原生充电
芯片 ID 探测失败也仍是待调查项，不能因本机没有电池就忽略 USB 供电。
`release_ready=false` 在完成这些核对前保留。

`tools/f50pro-ram-trial.py` 仅从已登记的生产根、内核和本机备份模板
生成 RAM 试验镜像，不连接或刷写设备。实际写入／重启仍须用户授权。
试验启动先恢复 Android 下次启动选择，关闭 NV 写回并将存储设为只读；
根文件系统只在 RAM 中展开，不使用固定的 Android A／Linux B 假设。

## 第二轮 RAM 试验结果

本机板号 4，用户授权应用第二轮镜像。正式原生启动适配器在复核备份后，
将本机模板绑定到新的共享内核和 F50 Pro 配置；对侧 BSP 已一致，无需
重复写入。三镜像／dtbo 回读与 misc 提交成功，随后正常启动。

- 产品标记 f50pro，mux layout 为 mu3356，实际 chip=0、psim=1；
  原始卡位 4、逻辑 SIM2，与原厂当前选择相同。
- 注册及 IPv4/IPv6 地址获取成功，约四分钟观察内未出现首轮 CP 断言。
  GPIO LED 服务运行，当时用三通道合成 Wi-Fi 白色、当前卡位网络 GPIO
  为蓝色；用户随后报告混色，不能把当时的 sysfs 值记成灯色验收通过。
- FGU 未注册虚拟电池；屏幕、电池历史与充电策略未启动。NV daemon
  明确使用 writeback=off，sdhci 写保护为 Y，mmcblk0 为只读。
- 外网 Ping／DNS 无回包，不能宣称蜂窝数据通过。返回 Android 后，同一
  原始卡位仍为 4、同一逻辑 SIM2 使用 3gnet，Ping 为 3/3；RAM 试验为
  空 APN。APN 差异与数据链路需要进一步对照，不能直接认定欠费或 SIPA
  驱动故障，不增加重置／重拨兜底。
- 原生充电芯片 ID 探测仍失败。wcn/usb 温度读数为 124872，Android
  对照也相同；不据此直接改动温控或伪造温度。OTG、按键、NFC 尚未验收。

试验正常返回 Android A，boot_completed=1；没有改动 GPT、userdata、
NV 或 IMEI。第二轮日志在 `work/f50pro-stock-reference/trial-profile-mu3356/`。

## 原厂板号、单待与灯控复核

拓扑查询必须先识别 MU3356/MU5358，再读取 `board_id`；两款同号板的
接线不同。MU3356 已识别板号 0～6，其他板号仍需确认实际路由。
原厂界面将外置槽编号转换为原始位置 4/3，AT 的逻辑栈编号仍为 1/0。
网页物理卡选项、查看卡槽名称按实际 mux 转换；提交的卡位 ID 不变。
`board_id=4` 只是本次样机，不会成为其他批次的默认值。

第三轮使用同一镜像、同一卡位和框架，将 RAM 中 APN 改为 3gnet 后仍未
收到外网探测回复。因此 APN 不是已确认根因，也不将 3gnet 写成产品默认。
随后已正常返回 Android。原厂实测 `car_mode_dual_sim_switch=0`、选中
原始卡位 4：其 RIL 关闭逻辑栈 0，只开启栈 1；旧 RAM 配置却同时开启
两栈。先补齐首次导入的单待意图；用户随后明确要求新增双待开关默认
关闭，因此当前新安装固定 dual_standby=0，仅允许所选数据卡射频。
保留用户已经保存的 OpenWrt 选择，不强制改成“两个外置槽”。
此差异与外网无回包之间的因果仍需实机核验。

实际 F50ProV1.0.0B22 的 Lights HAL 使用单个 GPIO 发光通道，不将三个
通道同时点亮来合成白色；网络类型 8/9/11 先清其他 GPIO 和 PMIC green，
再点目标通道，Wi-Fi 类型 101/102/103 同样先清 PMIC red。
`sprd-leds-bltc.ko`（SHA-256
`84ed3f41d731792b2c7b87c2fd7cda37b0169b256b6dde6db8073b2e89bfb322`）
中 `sprd_led_set(0)` 清除 DT base 上的 `3 << (channel * 4)`，并非修改
充电寄存器。样机 DT 为 ump9651-bltc、base 0x180，红/绿通道为 0/1。

新增 F50 专属 `f50pro-led-handoff` 模块从 DT 取得 base，先清上述两个
通道的 RUN/TYPE 位（0x33）并回读。后续按实际 HAL/模块证据补齐两个
独立白灯：sc27xx:red 为 Wi-Fi 白灯，sc27xx:green 为网络白灯。
GPIO green 是绿色，不能充当白灯。驱动使用原厂 UMP9651 的模块/时钟
使能位置 0x2008 bit9 / 0x2010 bit7、DT base bit12 清除，以及
base+8+channel*16 的 period=255、duty=brightness；不改电流及蓝通道。
共享内核虽编译此模块，默认 enabled=false，不声明自动加载 alias；
只有 F50 产品的 modules.d 传 enabled=1，U30 Pro 不加载。
GPIO 服务也按原厂先灭再亮，仍由既有注册/无线事件触发，不轮询 AT。
用户确认首个 handoff 试验的网络灯已正常，但 Wi-Fi GPIO green 实际为
绿色；两个 PMIC 白灯的新驱动效果仍需目视验收，不能把离线测试或
sysfs 单色值当作实际灯色通过。

### 本轮 RAM 实机结果

用户单独授权本轮镜像应用及正常返回 Android。本机仍为 Android A / Linux B，
先逐项核对本机备份与两槽 BSP 均一致，再由正式启动适配器写入并回读三镜像
和 dtbo，最后提交 32 字节试启动记录；没有复制其他设备的分区或修改 GPT。
对应 Image SHA-256 为
`f275408d6f197164894ece17c729ee7e4975de15e9634cdc77973d3ae259f9a6`。

- mux 仍为 board 4、chip=0、psim=1，原始卡位 4 / 逻辑 SIM2；
  RPC 返回当前两逻辑栈对应物理卡位 `[0,4]`。
- 首次导入射频策略为 `0 1`，两栈 AT+CFUN? 实际回读为 0 / 1，符合
  本机原厂单待状态。没有改成“两个外置槽”，也没有切换物理 SIM。
- 数据走 sipa_eth8，IPv4 和 IPv6 外网 Ping 分别 3/3、0% 丢包，运营商
  DNS 返回 A/AAAA；本轮默认 APN 未作前次的手动 3gnet 对照修改。
- F50 PMIC handoff 完成关闭及回读；网络 GPIO 仅 blue=1，Wi-Fi 仅
  green=1。用户确认网络灯正确，Wi-Fi 是绿色，白灯映射需要上述修正。
- 观察时无 CP assert；无屏/无电池服务隔离正常，NV writeback=off，
  eMMC 软件写保护及块只读均为 1。原生充电芯片 probe -5 仍存在，与
  原厂已有观测一致；不能据本轮数据联网通过声称 OTG/NFC 也已验收。

本轮通讯成功与单待配置修正相符，但没有做单变量因果对照，不将其表述为
所有历史无回包问题的已证实根因。原始日志在
`work/f50pro-stock-reference/trial-board-led-20261105/`，不作为生产输入。

### 可配置状态灯与开机动画

按用户要求默认网络灯为 4G 蓝、5G 白、未注册红；Wi-Fi 为 2.4 GHz 绿、
5 GHz 白。LuCI「系统 → LED 配置」提供上述五种状态的独立颜色选择、
两组灯开关与白灯亮度，GPIO 彩灯按其 max_brightness=1 只提供开关能力。
每组先关闭全部 GPIO/PMIC 通道再点选一个发光通道，避免混色；配置
修改触发 procd reload 事件立即应用。旧 led-status/mu300-led 调用转交
同一 F50 灯控 owner，不再另写同名 PMIC 节点。

F50 服务在 S11 启动红/绿/蓝/白跑马灯；S99 完成服务写入 /run 的启动
完成标记并发事件，取消动画定时器后显示正常状态。服务晚启动/重启时
读取标记，不重新播放开机动画；先订阅再复核标记，避免完成事件竞态。
只有启动动画按帧定时切色；启动完成后的灯控依赖既有注册、无线和
配置事件，不增加 AT 查询或持续定时轮询。页面可关闭开机动画。
F50 服务及完成标记服务只在 F50 产品启用，U30 Pro 原有屏幕/灯行为不变。

看板 IMEI1/IMEI2 的括号改为当前实际卡槽名称：本次样机为
IMEI1（内置 SIM1）、IMEI2（外置 SIM1）。mux 切换后名称随实际路由更新，
IMEI 的逻辑编号和号码不交换。只读 logical_cards 由既有物理卡控制器产生，
MU3356 的位置 4/3 分别显示外置 SIM1/2；MU5358、V50 使用各自映射。
主页沿用原有可见状态刷新周期更新标签，不增加 AT 请求或独立轮询定时器。
MU300 仓库同步支持 V50 的内置/外置名称，E5 依用户更正不接入此更改。

### 两路卡源组合及双卡双待

原厂框架 `handleTwoEsimAndTwoPsimBootAction` 分别处理两个 mux，并在
DSDS 开启时允许另一逻辑栈驻网；硬件/原厂流程没有“一内置一外置”的
强制限制。此前只保存了默认上网物理卡，未完整保存非上网栈的选择，
是本移植的缺口，不能把一次启动的 mux 状态称为所有版本的固定组合。

F50 Pro「SIM 卡管理」增加“卡源组合”：分别选择 IMEI1/IMEI2 对应卡源，
只列本机 board_id 真正存在、且能路由到该栈的卡位。board 4 可组合
双内置、两种内置/外置混合、双外置；board 0/1/2 没有外置选项，board 5
只有两个固定外置卡源。外置 SIM1 仍对应 IMEI2，外置 SIM2 对应 IMEI1。

`f50pro-card-pair` 只负责组合事务，实际切换复用现有 RF owner/互斥与
SPACTCARD、SFUN5/3/2/4、原厂 5 秒 GPIO 切换间隔及回放。两个卡源
独立保存到 f50pro_route0/1，单独改上网卡也同步保存实际两路组合。
仅改变非上网栈时不 ifdown WAN；改变上网栈时保留原 autostart 意图。
失败恢复两路及原配置，不自动选择另一张卡。未插卡/关闭射频的卡源也可
保留；不为了验证卡源而开启用户关闭的射频。冷启动的卡就绪判断交由
后续公共 dual-radio 初始化，不在组合回放中重复等待空副卡。

双卡双待沿用公共 radio-allowed/sim-radio/data-sim/mobile-data 和异步作业
机制，只扩展 F50 Pro 产品能力，默认关闭。关闭时两路射频互斥且可都关；
开启双待允许用户分别启用两路，不自行把已关闭的卡打开。默认上网卡
始终单独控制。原 U30 Pro 双栈行为保留，不移植新的默认关闭策略给它。
首次安装只读导入 Android 的实际两路 selector，不写 Android NV，已有
OpenWrt 组合不被导入脚本覆盖。离线回归不代替双实卡驻网验收。

### 本轮离线回归记录

- `20261104-211159-f50pro-complete-pair-standby-ui-regression-61849`：
  15 项卡位/双源事务、16 项公共射频、SIM 页面各布局检查通过。
- `20261104-211423-f50pro-pair-led-final-root-78678`：翻译菜单覆盖、
  当前生产源与 F50 根逐项比对、目标 ucode 编译、灯控映射及生命周期通过。
- `20261104-212008-f50pro-led-pair-ram-trial-94375`：仅生成文件的新版
  RAM 三镜像校验完成，含两路来源及默认关闭双待；没有执行设备写入。
- `20261104-212101-u30pro-isolation-after-f50pro-pair-94406`：同一固定
  staging 切回 U30 Pro 后，原屏幕/电池服务启用，F50 灯控服务及模块
  自动加载入口移除，当前源与目标根及目标运行回归通过。

镜像已包含最新正式源码及模块，而非仅修改实机。上述均为离线检查，
新白灯、双待和卡源组合的实际硬件验收仍待单独授权后执行。

### 新版卡源与双待 RAM 验证（本机 board 4）

用户随后单独授权写入新版备用 B 槽启动镜像、试启动及临时卡源/射频测试，
结束后恢复原配置并返回 Android。记录目录为
`work/f50pro-stock-reference/trial-led-pair-20261105/`；不作为生产输入。

- 经正式 native 启动适配器写入并回读校验三镜像；两槽 BSP 原已一致，
  本轮未重写。Image 沿用前述已验证版本，boot SHA-256 为
  `aa197047ee0d9f2cb45249f61de8af00912c84c972162ca504189e785c01fd30`。
- 启动后实际卡源 `[0,4]`、默认双待关闭、策略与 CFUN 均为 `[0,1]`，
  数据走 sipa_eth8，IPv4/IPv6 外网各 3/3 成功。
- 通过真实 LuCI RPC 异步作业将组合切到 `[3,4]`，再重复应用相同组合，
  最后恢复 `[0,4]`。未使用的逻辑栈保持 RF-off；两次非上网卡源操作期间
  WAN uptime 连续，数据接口未变，没有为未插的外置 SIM2 开启射频。
- 开启双待不会自行启用副卡；显式启用后 CFUN 为 `[1,1]`。关闭双待
  恢复 `[0,1]`。单待下再启用逻辑栈 0，确认为 `[1,0]`；关闭后
  `[0,0]`，最后重新启用数据栈并恢复 `[0,1]`。最终数据联网自动恢复。
- 实际登录网页检查了卡源选项、默认值、可用的双待开关及手机布局。
  新开页面的 SIM/LED 视图无 JavaScript 异常、无横向溢出。
- 两个 PMIC 白灯节点正常注册；5 GHz Wi-Fi 白灯亮度实际为 127。
  临时改为白灯亮度 63，再切蓝灯，确认白灯先熄灭且只有蓝 GPIO 点亮；
  后续还原原配置。当前注册缓存为 NR（rat=11），网络白灯符合规则。
  开机完成标记存在，动画已结束，没有在正常状态继续跑帧定时器。
- 全程 NV daemon 为 writeback=off，eMMC 驱动写保护及块设备只读均为 1。
  观察期间无 CP assert/阻塞告警。恢复原卡源/单待后正常重启，确认
  Android A、boot_completed=1、board 4、卡位 4、DSDS=0、chip=0/psim=1。

本机只有一张有流量的外置卡，因此这里只证明双外置**路由**可配置及
双栈射频可控，不声称已验证两张真实外置卡同时驻网。用户本轮没有目视
跑马灯及实际灯色，保留到下轮确认；GPIO/PMIC 回读不替代目视验收。

用户指出射频区仍只写 SIM1/SIM2，已补为实际物理卡源名称及 IMEI 逻辑
编号；确认弹窗和无障碍名称同时使用此标签。刷新复用已有周期及只读
来源查询，不新增定时器，不改变提交给射频 owner 的逻辑 slot 0/1。
这项文案补齐发生在本轮已返回 Android 之后，未冒充已热部署。
对应 `20261104-213147-f50pro-radio-source-caption-browser-95874` 的三语言、
两种宽度、路由变化/查询失败、确认操作及逻辑 RPC 编号检查通过；
`20261104-213259-f50pro-current-rf-caption-root-95891` 已将最新文案收入
正式 F50 根，94 项当前源比对和目标运行回归通过。

### USB、CPU、NFC 与实体键补齐（2026-11-05）

本轮先只读采集同一 MU3356、board 4、F50ProV1.0.0B22 的 Android：
`work/f50pro-stock-reference/hardware-completion-20261105/`。这些记录
是调查证据，不作为正式构建输入；不能推断所有板号均安装同一种充电芯片。

- **USB 外部供电主机**：原厂 DT 有 bq2560x/vddvbus，但原厂驱动同样
  报充电芯片 I/O 失败，不能把 DT 的节点当成芯片实装证明。F50 无电池，
  新增明确的产品启动参数 `f50pro_external_power_only=1`，由 MUSB 与
  PD 共用，禁止对外升压；数据主机不再因无法取得电池产品的升压 regulator
  而无法启动。必须实际有外部 VBUS 才进入主机状态，支持设备／自动恢复。
  网页标明主机需要有源扩展坞。不绕过原状态机，不直接写充电芯片寄存器。
  U30 Pro 不带此参数，原有主机供电、Type-C 与电池路径保留。
- **CPU 调压与温控**：本机两槽 SML 均通过现有双电压域结构 ABI 检查；
  摘要仅用于证据，不作为固件白名单。沿用原生 SMC、动态 policy/OPP 和
  本机 SML 分区，不另造一套调压实现。原厂 policy0 是六小核、policy6
  是两大核；原厂运行时 SoC 档位为 90/100/105/115°C。随后实际核对 DT
  原始值为 70/85/105/115°C，Android 启动后另有策略调整，二者不能混称。
  OpenWrt 目前保留本机 DT 的阈值及原有保护，不擅自提高到运行时值。辅助 wcn/usb
  温度在原厂也为 124872 m°C，不伪造读数或提高温控阈值。实机首次只查
  原厂零偏移和真实能力，不在适配验证中擅自降压。
- **NFC**：原厂 fm11tag 使用 `/dev/i2c-4`，复位脚空闲高、访问低。
  F50 专属模块从本机 `/ntag_fm11_gpio` 解析 GPIO，默认不自动匹配，
  只由 F50 产品明确加载。原生工具在访问前拉低、正常退出及终止时恢复高；
  新增只读 `probe`，仅读能力容器，不改标签内容。硬件复位入口不存在时
  不虚报支持；U30 Pro 继续原访问方式。手机碰一碰验收不能被只读探测替代。
- **实体键**：用户确认仅有一枚切卡键，默认无功能。复用事件驱动的公共
  keys owner，F50 只处理实际 KEY_HOME（102），忽略原厂通用 DT 中的
  电源／音量占位键。网页可分别保存短按、长按 3 秒的无动作、切换上网卡、
  Wi-Fi 频段或 NFC；默认不切卡、不关机、不额外唤醒灯控。切卡复用
  实际卡源和既有射频事务，不按运营商或内置／外置猜另一张卡。

`20261104-221153-f50pro-usb-data-role-final-kernel-12844` 已编译匹配的完整
Image/模块，Image SHA-256 为
`ed60c65c468aa301b592351e6e687420104506df082ee4900273d4a4df84038e`。
主机使能与状态机共用数据角色判断，手动主机不会仍被原始 ID 悬空挡住；
F50 的 host-idle 阶段也处理外部 VBUS 插拔。原 U30 Pro 的 ID 判断未变。
`20261104-221253-f50pro-peripherals-final-root-trial-16797` 完成 99 项当前源比对、
目标 ucode 编译和原生运行回归。USB 策略、PD 禁止升压、NFC 退出恢复、
按键默认无动作及三语言手机布局均做离线检查；不将其称为硬件验收。
新版 RAM 文件在 `trial-peripherals-final-20261105/`，未获新一轮授权前不写设备。

用户确认只有外置 SIM1 插卡；双外置路由及射频已验证，两张实卡同时驻网
仍待具备第二张卡。灯色目视验收、正式安装／卸载／发布包按本次要求暂缓。

U30 Pro 的 `20261104-221520-u30pro-final-peripherals-isolation-18268`
完成同一 staging 的反向切换检查，F50 专用服务／自动加载项移除，原屏幕／
电池服务、CPU／温控和目标运行回归通过；不额外复制根文件系统。

### 本轮外围硬件实机验证及返回 Android

用户已单独授权本轮 B 槽三镜像及 32 字节 misc 试启动，完成后返回 Android。
记录目录为 `work/f50pro-stock-reference/trial-peripherals-final-20261105/`。

- 写入前核对两槽本机 BSP、原始控制块和机型/板号/卡源；正式启动适配器
  确认 BSP 原已一致，不再改写 BSP。三镜像写入、回读后提交试启动记录。
- MUSB/PD 实际读取到外部供电策略。临时数据主机启动、USB 根集线器
  注册成功，整个过程 Type-C 仍为 sink；随后自动恢复 auto/device，NCM
  管理连接恢复。本轮未接真实有源扩展坞，不冒充外设枚举/传输验收。
- NFC 实际读出 Type 2 标签、872 字节容量，访问前后复位均为高。
  本轮不改 EEPROM/NDEF，也未做手机碰一碰的目视验收。
- CPU 两域实际支持调压，频率表与本机 Android 对应：六小核最高
  2.041 GHz、两大核最高 2.210 GHz，偏移始终为 0。温度、原始 DT 的
  被动档位和 CPU cooling 绑定可读；未擅自改压、改温控档位。
- 实机发现镜像漏带 `mu300-keys`，已在 `tools/u30pro-runtime.py` 注册
  共享 C 源编译，组装入口要求完整 9 项 runtime，目标根检查新增真实
  ARM64 程序摘要、可执行性及调用验证，避免只有服务脚本却缺可执行文件。
  将本次正式构建程序热补到 RAM 后，事件 helper 启动成功；向实际 input
  设备注入短按/长按事件，默认无动作，卡源和设置不变。网页默认值为 none。
- 本轮实际网页初次载入已看到按键、NFC、外部供电主机、CPU 调压和物理
  卡源标签；跨页面自动化遇到 LuCI 异步加载异常，后续登录重试也未完成，
  不记为整套实机网页回归通过，不在没有归因的情况下改 LuCI 核心。
- 原卡源 `[0,4]`、RF `[0,1]`、默认关闭双待均保持；蜂窝 IPv4/IPv6
  外网各 3/3 成功。全程 NV writeback=off，eMMC 软件写保护及块只读为 1。
- 正常返回 Android A，boot_completed=1、board 4、物理卡位 4、DSDS=0、
  chip=0/psim=1。原 Android boot/vendor_boot/init_boot/dtbo 摘要逐项一致。
  本轮 Android 上传 staging 在验证成功后清理，电脑备份及诊断记录保留。

按键构建遗漏的修复通过 `20261105-053232-f50pro-button-runtime-root-regression-20052`
目标根回归。包含该修复的后续 RAM 文件位于 `trial-peripherals-keys-20261105/`；
不声称这些重生成文件已经再次写入机器。正式发布、灯色目视、双实卡驻网仍暂缓。

用户随后要求启动 OpenWrt 自行查看，已复核本机当前 B 槽仍是上述已验证
三镜像，仅写 32 字节临时启动记录重启；原 Android A 不变。进入 RAM 后
补入同一正式构建的按键程序并校验摘要，保留 NV writeback=off 与存储只读。
为手动查看取消了已逐项核对 PID/父子关系/命令行的 600 秒试验回退进程；
机器保持 OpenWrt 供用户查看，主动重启仍回 Android。此操作只控制本轮
试运行，不改变正式默认启动或诊断镜像的超时策略。状态记录在
`trial-peripherals-final-20261105/manual-inspection-start.txt`。

### 查看卡槽默认跟随上网卡

用户手动查看时发现初始页面仍显示内置 SIM1：旧公共前端将缺省选择固定为
逻辑 0，且浏览器旧 session key 无法区分隐式默认和用户主动选择。
修复为缺省自动跟随实际数据栈；`sim_get` 增加只读 actual_sim，来自既有
`/run/mu300-data-sim-actual`，尚未发布时使用已保存的 data_sim 意图。
自动模式先完成这项无 AT 的查询，再发该卡的状态/AT 请求；并发查询去重，
不增加独立轮询。用户手动查看另一栈仍保留，并可明确切回自动。
物理卡名继续按本机板号 mux 映射，不更改 AT/IMEI 的逻辑编号。

选择意图使用新的浏览器 session key，旧版隐式 SIM1 默认不再覆盖当前数据卡；
SIM 管理成功切换数据卡后恢复自动跟随。数据栈改变及物理名称更新复用已有
状态刷新，查询失败不悄悄向逻辑 0 发 AT。网页、接口、英文/土耳其文目录及
正式 sources/finish 同时更新，不只修改实机。

`dashboard_sim_follow.js` 覆盖首次实际 SIM2、actual 与 saved 不同、并发、
外部切卡、手动查看、恢复自动、成功切卡后跟随、读取失败及单卡。
原 SIM 页面控制、60 组主题/宽度/语言选择器布局回归通过。已热部署当前
RAM 机器，实际网页验证自动显示外置 SIM1 → 手动内置 SIM1 → 自动外置
SIM1，实际状态 RPC slot 依次为 1/0/1，数据卡未切换。多页面导航时仍捕获
此前 LuCI 异步加载异常，不据此宣称 LuCI 核心已修复。

### 按键切频段保留 AX 与 Wi-Fi 灯就绪事件

用户反馈按键切频段把 AX 改成 N/AC，随后纠正热点本身正常、只是自动
设置及灯态不对。现场确认旧 `mu300-wifi-band` 确实写死 HT20/VHT，
不是 AIC 或 SDIO 故障，不回退工作驱动。公共脚本现保留 HE 模式，
分别记住两频段的 HE20/40/80 选择；首次 2.4 GHz 默认 HE40，5 GHz
按当前国家允许的信道/带宽使用 HE80。2.4 GHz 不支持 80 MHz，不能
把 AX 与 80 MHz 等同；显式保存的合法 HE20/40 选择不强制覆盖。
SSID、密钥、加密、国家和发射功率不被频段切换重写。

旧灯控由网卡 add 等较早事件读取 netifd radio.up，可能读到启动尚未
完成的状态后一直灭灯。F50 灯控改为直接订阅内核 RTM_NEWLINK/DELLINK，
仅处理选定 Wi-Fi 接口，并查询实际 hostapd ENABLED 状态与频率。
删除早期 net hotplug 刷新入口及其专用事件，正式 sources 刷新移除旧
文件，不让新旧两套 Wi-Fi 刷新共存。正常状态无轮询定时器。

21 项频段/信道回归通过（1 项依赖完整 wifi-scripts 镜像的环境项跳过），
5 项 LED/其他产品隔离测试在 WSL 通过；目标根中实际灯控程序的启动、
配置、注册和 12 项 Wi-Fi 就绪事件生命周期检查通过。源码/服务/退役
入口同时进入正式组装，未重编不变的内核。

热部署后通过用户实际配置的 long=wifi-band 入口往返验证：
2.4 GHz HE40、AP ENABLED、green=1/white=0；随后 5 GHz HE80、AP
ENABLED、green=0/white=127，未靠下一次注册事件或轮询点亮。
最终保持 5 GHz 信道 36、实际 80 MHz，蜂窝 WAN 仍 up；凭据/国家/
功率配置摘要前后一致。记录为
`trial-peripherals-final-20261105/wifi-ax-led-live.json`。这些是软件调用
同一按键动作的实机结果。随后用户确认 NFC 和实体长按均可用；
扩展坞用户验收按要求延后到打包后，不在本轮继续测试。

## 2026-11-21 本分支设备的 NFC 对照

用户明确确认切换原厂 Android 并配合手机碰触，随后另行确认正常关机并亲手拔掉供电。
标签读取期间的 GPIO 片选操作是同轮只读诊断的临时步骤，每次退出后都恢复高电平。

上述读出 872 字节标签和手机验收来自上游作者的设备。本分支测试设备的 NFC
开机同步失败。OpenWrt 下用设备树指定的片选脚 GPIO 179，确认可拉低且退出后
恢复高电平。通过 I²C4 读取 `0x57` 的标签头反复出现 I/O 错误。20–150 毫秒
等待、分段或逐字节读取、保持控制器唤醒均未获得有效标签头。

在同一设备的原厂 Android B28 下，管理接口显示 NFC 已开启。使用原厂
`fm11tag` 的片选接口与原厂 `i2ctransfer` 做同样的只读检查，同样返回
I/O 错误，手机碰触也没有反应。问题在两套系统均复现，尚未确定是标签、
供电还是板级线路。同步脚本现在保留失败阶段和底层诊断，Linux NFC 回归
15 项通过，含日志不泄露 Wi-Fi 凭据的检查。

设备正常关机并拔掉所有供电 20 秒后重新接电。原 OpenWrt 镜像及数据层正常
启动，配网同步仍报错。连续五次标签头读取均返回 I/O 错误，片选脚回到高电平。
用户用手机重复靠近和移开 NFC 区域时，设备树指定的场检测脚 GPIO 177 在
65 秒监测窗口内无电平跳变。继续区分供电、I²C 线路和标签本体需要板级测量。

## 2026-12-02 B28 充电与 USB PHY 核对

- 正在运行的 MU3356 中，I²C `6-006b` 对应 B28 的 `charger@6b`，兼容串是
  `ti,bq2560x_chg`，当前无驱动绑定。OpenWrt 的 `u30pro-sgm41513` 虽匹配该节点，
  却丢弃 `0x6b` 的 ID 读取结果，并固定将 `0x1a` 作为硬件地址。实机在 `0x1a` 读
  芯片 ID 返回 `-EIO`，未注册充电电源设备。
- 从 B28 完整 OTA 提取 `vendor_dlkm`，分区 SHA-256 核验为
  `e53390d964ff8065384fbf47cf4b8d15d85007b5cc9bc4b8b3aff710f4191d4c`。原厂加载
  列表包含 `bq2560x-charger.ko`，模块 SHA-256 为
  `d774d04639fc2fc5f68f42464f7348c0e831448928de1f823884028dbeaa5074`。
  反汇编确认原厂 probe 先用设备树地址 `0x6b` 读 ID 寄存器 `0x0b`，仅在读取失败
  时把 I²C client 的地址切至 `0x1a`。原厂模块包含多个料号分支，因此仅凭兼容串
  无法确认本机实装型号。保留现有供电设置；本次未进行 I²C 寄存器试验。
- 当前 USB PHY、MUSB、PMIC BC1.2 与 `sc27xx-typec` 均绑定成功。USB UDC 处于
  `configured`，通过 USB 网络读取上述状态。原厂 B28 的 PHY `reset-names`
  只有 `phy_rst` 和 `utmi_rst`，MUSB 使用相同两条复位线，设备树设置为 peripheral。
  驱动现在按可选复位线处理未声明的 `otg_rst`，已声明的资源获取失败仍返回错误。
- BC1.2 的四次 PHY 等待属于正常延迟探测，随后成功完成检测。生产代码改用内核的
  延迟探测接口记录等待原因，并修正工作线程创建失败返回成功及通知注册失败未回收
  线程的问题。AW35615 的启动参数是外置控制器选择标记，参数缺省时由已绑定的
  UMP9651 Type-C 驱动接管。USB 改动已编译验证，设备仍运行核对时的版本。

F50 Pro 无电池，产品内核关闭 SGM41513，组包会校验最终内核配置中的禁用状态。
USB 主机使用外部 VBUS。USB PHY、BC1.2、Type-C、PD 和 PMIC 稳压器仍按产品原有
配置构建，保留 USB 数据识别和外部供电策略。

`r20261202.095601` 已在本机干净重装并完成分区回读。运行内核确认 SGM41513 已禁用，
启动日志中 SGM ID、`otg_rst`、BC1.2 等待 PHY 和 AW35615 缺省四类告警均为零。
PHY、MUSB、BC1.2 和 Type-C 正常绑定，USB 设备以 High-Speed 枚举。热点正常启动，
蜂窝接口 12 次 ICMP 往返零丢包。SDIO 仍记录一次启动阶段的 CMD5 超时。

## 2026-12-03 原厂设备树与 OpenWrt 实机对照

下载的 MU5358 Android 15 6.6.46 源码包含 UMS9632 公共定义及多个参考板。
例如参考板的充电节点使用 `Sgm,sgm41511_chg`，本机 B28 声明的是
`ti,bq2560x_chg`。板级判断以本机 MU3356 的 B28 镜像和运行时状态为准。

从 B28 `vendor_boot` 提取基树，与早先归档的原厂基树逐字节一致。本机
`dtbo_a`、`dtbo_b` 有效数据完全相同。对可套用的 DTBO 逐个重建，第 1 项
（从 0 计数，条目 ID `0x160000`）与 OpenWrt `/sys/firmware/fdt` 最吻合，
各有 1401 个节点，其中 1399 个路径相同。主要外设节点的硬件属性一致，
`ufs@2000000` 在原厂重建树为 `okay`，OpenWrt 实际启动树为 `disabled`。
该机的系统存储由 `mmc0` 上的 eMMC 提供。其余差异涉及启动信息、内存保留、
硬件信息节点及符号表。内核启动后改写的壳温输入通过 `/proc/device-tree` 单独核对。

| 功能 | 同机 OpenWrt `r20261202.161156` 只读核验 |
| --- | --- |
| CPU、存储、RTC、看门狗 | 8 核在线，两组 CPU 调频策略存在。eMMC、只读 SquashFS 和 ext4 可写层在线。PMIC RTC 已注册，两个看门狗报告 active。 |
| Wi-Fi、蜂窝 | `mmc2` 的 AIC Wi-Fi 热点已启动，总线 SDR104 204.8 MHz。异常中断、超时及 CRC 为 0，调谐计数中的 1 次来自先前的 PIO 试验。SIPA 已绑定，蜂窝接口 `sipa_eth8` 三次公网 ICMP 往返均通过。 |
| USB、供电 | MUSB 设备端已以 High-Speed 枚举，BC1.2 和 PMIC Type-C 驱动已绑定，当前为 device/sink。充电器节点仍在共享基树，产品关闭 SGM41513，当前无电池或充电电源设备。 |
| 按键、LED、蓝牙 | `gpio-keys`、网络与 Wi-Fi GPIO 灯，以及 PMIC LED 均已注册。蓝牙服务已启用，射频处于关闭状态。本轮未触发按键、切换灯色或做蓝牙配对。 |
| 温控 | SoC 约 40.5°C。WCN 和 USB 两路读数都为 124.872°C，恰好等于原厂 ADC 查表上限。四个壳温节点的实际输入已核对为 `board-thmzone`，读数约 39°C。 |
| NFC、音频 | 原厂树保留 NFC GPIO 和音频协处理器节点。当前日用内核未启用 NFC，设备节点不存在，ALSA 也未注册声卡。 |

本轮保持 OpenWrt 在线。USB 主机／OTG、两张实体卡同时驻网和 Wi-Fi 客户端
吞吐不在这次只读验证范围内。

### GPU 老化补偿

同机 Android B28 重建树与 OpenWrt 运行树的 ASE 链编号一致。0 由 PMIC
核心供电驱动注册，1 是 `sprd,mali-natt` GPU 的 `ase-gpu`，2、3、4
由两组 CPU 调频驱动注册。日用 OpenWrt 没有该 Mali 驱动。原版 ASE
在探测后 120 秒检查全部链，GPU 有非零校准数据却没有回调，因此实机在
约 120.4 秒记录了 `sys(1) is not init sys ops`。

产品内核显式跳过 `ase-gpu` 的初始化和定期检测，保留设备树、硬件链编号及
五条链的寄存器布局。PMIC 和 CPU 仍按原有顺序注册、测量并报告错误。
离线检查覆盖产品开关的两种状态、活动链缺少回调的报错及后续检测调度。
Linux 6.12.94 已编译，新 Image 与回执一致，261 个模块与准备根逐字节一致。
第一轮干净安装 `r20261203.140056` 等过首轮 ASE 检测后，没有再出现 GPU
链缺少回调的报错。

### CPU7 老化补偿

`r20261204.074612` 启动约 120 秒后，`ase-core7`（链 4）三次报告供电未就绪，
并采用 50 mV 的兜底补偿。第四次测量完成并报告 0 mV。两组调频策略及 8 颗 CPU 均在线。
同机 B28 与 OpenWrt 树都将这条链的 CPU 掩码设为 `0x80`，并指向 UMP9651 的
`sprd,ase-pwm` 和 `sprd,ase-pwm-reg`。

B28 原厂 `sprd-ase-driver.ko`（SHA-256
`afbce2a1ce8f305d063590627e630b1e57ca4dfd1ce4f3bb9885628f980398ed`）
在 ASE 期间暂停 CPU 深度空闲。它先请原有调频回调准备测试电压，再按设备树
打开对应 PMIC 的 PWM 模式，等待 20 微秒后进行测量，最后恢复原有供电模式和空闲策略。
Linux 6.12 移植已补齐该顺序，保留原有链编号、重试和保护性补偿。
离线测试覆盖两种 PMIC 寄存器格式、原先已处于 PWM 的情况及测量失败时的恢复顺序。
干净刷入 `r20261204.085055` 后于开机约 156 秒复查，链 0、2、3、4
均完成首轮检测，链 4 测得补偿 3.125 mV，未再出现供电未就绪和重试。

### SIPA 基带资源代理

B28 的 DTBO 第 1 项重建树（SHA-256 `0adadb3100ff575ff5beee9c52c8110f6a155b8ed42bf1948d94b52169925a66`）
与本机 `r20261203.140056` 启动树（SHA-256 `3e46c8674a1c6733899f3aac8cab54a7126fbc732399d4ff4b4f5f9982bb92eb`）
在 `/soc/ipa-apb/sipa-dele` 和同级 `sipa@25220000` 的属性逐字节一致。
代理节点声明 `sprd,orca-sipa-delegate` 和 phandle。`ipa-base`、FIFO 深度及中断由
SIPA 核心节点提供。该轮实机只读检查确认代理已绑定且 `sipa_eth8` 为 `LOWER_UP`，WAN 在线。

原探测函数读取的 `mem-base`、`reg-base` 和两个 FIFO 深度在编入产品的代理驱动中无消费者，
读取失败后原代码仍继续初始化。B28 `vendor_boot` 中的原厂 `sipa-dele.ko`
（SHA-256 `dde923ddf18bd786dc60bea57d086468f4cdd1162d44ec0f214f0604af00ef13`）
也在解析失败后调用 `cp_delegator_init`。删除这段解析和空转的配置结构。代理仍通过 PSCP 的
`SMSG_CH_COMM_SIPA` 分配资源，DMA 仍由 SIPA 核心管理。
新 Image 已编译并通过源文件及内置代理符号校验，40 项 SIPA 流控、收发、缓冲区和生命周期
离线回归通过。第二轮干净安装 `r20261203.145216` 后原代理解析错误消失，
蜂窝 WAN 已上线。

### SIPC 传感器邮箱

同一对设备树中的 `/sipc-virt` 处理器节点及邮箱控制器属性均一致。
`core@6` 是 PM_SYS，只有第一个 mailbox，硬件通道为 `<1 0>`。
`core@9` 是 CH，使用主通道 `<2 0>`，并声明传感器通道 `<6 1>`。
PSCP、NR PHY 分别保留 `core@5` 的主通道 `<3 0>` 和 `core@7` 的 `<4 0>`。
B28 `vendor_boot` 的原厂 `sipc-core.ko`
（SHA-256 `48ecdda0db5322fbe558e9c9a8078d79935743af57ee6a2a2802f32f0ad0ca5b`）
也对 PM_SYS 和 CH 无条件请求第二个 mailbox。当前实机报错来自 PM_SYS 缺少第二个声明，
其第一个 mailbox 和对应共享内存在启动中正常注册。

SIPC 现在按设备树声明检查 mailbox 数量，PM_SYS 或 CH 只有在声明第二个 mailbox 时
才注册传感器接收回调。主 mailbox 的失败仍是探测错误，传感器通道获取失败仍报告
具体错误码并维持原有主通道启动策略。九个离线分支覆盖 B28 布局、双 mailbox PM_SYS 布局、
既有接收回调及声明和资源错误。最终 Image SHA-256 为
`641d82bf21168a9bfe9905e176a8bfad1ed5348a65ecfcb2d1df3243ee15e31a`，
SIPC 和 SIPA 均为内置驱动，261 个配套模块与准备根逐字节一致。
最终构建和验证任务为 `20261203-142951-f50pro-sipc-mailbox-kernel-786011` 和
`20261203-143119-f50pro-sipc-mailbox-verify-789971`。第二轮干净安装
`r20261203.145216` 后未再出现传感器邮箱探测错误。

### 基带加载与监控的用户态唤醒锁

第三轮干净安装 `r20261203.152223` 的 `u30-modemd` 报告无法打开
`/sys/power/wake_lock` 和 `wake_unlock`。实机只读核对确认两个节点均缺失，
`/sys` 可写，基带进程 UID 为 0 且拥有 `CAP_BLOCK_SUSPEND`。该版本的
`state` 为 `freeze mem`，`mem_sleep` 为 `s2idle [deep]`，其内核配置启用
`SUSPEND` 和 `PM_SLEEP`。同机原厂 B28 `boot.img` 中的 Linux 6.6.98 内核
（SHA-256 `fc9bd8f2c77ec889cacb100a8723bb5714027fe5d97e03bbf44df117bb601435`）
内嵌配置启用了 `PM_WAKELOCKS`，关闭 `PM_AUTOSLEEP`。

F50 Pro 启用 `CONFIG_PM_WAKELOCKS=y`，沿用 Linux 的 100 个用户态唤醒源上限和
空闲清理默认值。Linux 按名称保持激活状态，重复获取同名锁不会增加引用。
首次 CP 加载先于监控线程启动，运行期重载由同一个监控线程串行调度。监控保留原有
`modem_control` 锁及引用计数。CP 加载器使用 `modem_control_loader`，使内层加载结束
可以释放自己的唤醒锁，外层继续保护并发的监控事件和重载后的 ALIVE 等待。
驱动校验的进程名仍为 `modem_control`，加载、验证、重放及 NV 事务沿用原有顺序。

构建 `20261203-190701-f50pro-modem-wakelock-build-908377` 和回归
`20261203-190931-f50pro-modem-wakelock-verify-912965` 核对 Image 内嵌配置，
确认配置差异仅为唤醒锁及其两个默认选项，休眠状态与 autosleep 配置无需变动。
两个 sysfs 属性、261 个模块和 ARM64 `u30-modemd` 的构建回执均通过核验。
离线夹具覆盖首次加载、引用计数及重载时两把锁交叠，17 项组包状态回归通过。
Image SHA-256 为 `1c6e33be5f351a6e3070999edc2b4dfed0f1da84c5ffea5216d10094042b218a`，
`u30-modemd` SHA-256 为 `bc917b7fc3047d26e2b82fdf84b343e5622361362c1d10fc66daf5f4a12ff4c2`。
第四轮干净安装 `r20261203.191032` 后，两个 sysfs 节点均可用，内核计数显示
两个基带唤醒锁在启动中各获取一次并均已释放。未出现节点访问错误，蜂窝 WAN
正常上线。离线验证覆盖重载交叠，实机本轮只验证正常启动。

### AIC8800 启动日志

本机 `r20261203.140056` 的启动记录有 544 条带 AICWFDBG 标签的 WARN，
其中 LOGINFO 504 条、LOGTRACE 34 条、LOGDEBUG 6 条。BSP 与 FDRV 的厂商宏
使用无显式级别的 `printk`，把设备探测、固件加载与射频配置等常规日志记成 WARN。
两个模块现在使用相同的 Linux 优先级映射和各自原有日志掩码。常规消息使用 INFO、
调试与跟踪使用 DEBUG，LOGERROR 使用 ERR，原标为 LOGINFO 的明确告警与失败继续使用 WARN。

本机探测 `/mnt/vendor/aic_userconfig_8800d80x2.txt` 后，成功从
`/odm/firmware/aic8800/aic_userconfig_8800d80x2.txt` 读取 2860 字节并解析配置。
可选文件缺失（ENOENT）使用 DEBUG，其他探测错误仍为 WARN，最终文件打开或读取失败仍报错。
原厂可选配置优先级、射频与固件参数、配置加载路径均维持原先的行为。

启动后 6.407 秒先出现 Wi-Fi 电源关闭日志，6.435 秒电源定时器发现总线非 UP，
7.390 秒一条固件消息也因总线非 UP 未送出。9.375 秒开始上电，9.616 秒调谐成功，
之后热点正常工作，监管域为 CN，`mmc2` 的错误计数均为零。两处报错均出自驱动的软件
状态检查，未取得该固件消息的命令 ID 或定时器安排来源，保留 SDIO 错误处理和级别。

本地增量构建 `20261203-144434-f50pro-aic-logging-kernel-794539` 重链了两个 AIC8800 模块。
`20261203-144602-f50pro-aic-logging-verify-798658` 核对准备源摘要、模块版本和日志格式，
通过 33 项 SDIO 时钟、发送、恢复及 Wi-Fi 配置回归。新增回归覆盖 BSP/FDRV 的日志掩码、
可选配置缺失、可选配置优先、意外打开失败以及最终加载失败。Image SHA-256 为
`641d82bf21168a9bfe9905e176a8bfad1ed5348a65ecfcb2d1df3243ee15e31a`。
第二轮干净安装 `r20261203.145216` 已核验这两个模块，原 544 条分类错误消失。

### FDRV 关停时同步撤销电源定时器

第二轮在 6.441 秒结束首次 cfg80211 配置，6.442 秒关闭 hostwake，6.444 秒完成
Wi-Fi 下电。6.470 秒一条 FDRV 电源控制定时器回调仍然运行。该驱动的空闲超时
为 30 ms。初次探测和最后一个接口关闭原先都直接设置 BUS_HOLD_ST 并下电，
没有撤销定时器。常规 stop 路径也在发布 BUS_DOWN_ST 前后给重排留下窗口，
且 `timer_pending()` 无法判断已出队却仍在运行的回调。

FDRV 现在用原有电源状态信号量串行化定时器排程、SDIO 唤醒与睡眠操作，以及
显式的 HOLD/DOWN 转换。先同步取消定时器再发布总线状态。回调只通知线程，
不获取该信号量或 SDIO host，意外发现总线不在线仍记录 ERR。FDRV 探测、最后一个
接口的 ndo_stop、失败清理和设备移除均在进程上下文调用同步撤销，且调用处未持有
SDIO host。定时器及信号量在首次可失败的 RX 分配之前建立，卸载可重复撤销，
原有重新上电、OOB 和 SDIO 传输路径继续使用既定流程。

另一次固件消息在 7.465 秒被拦截，随后设备于 9.204 秒正常开始上电。
产品启动包含 `iw reg reload`，Linux 的监管域重载会调用 FDRV 监管域通知，
因此它是候选触发路径。现有记录未携带调用位置或消息编号，保留监管域重载及
固件消息处理。FDRV 的该条 ERR 现附总线状态、固件消息名和编号，便于下轮实机确认。

`20261203-150713-f50pro-aic-bus-lifecycle-kernel-828666` 构建完成。
`20261203-150931-f50pro-aic-bus-lifecycle-verify-832827` 核对准备源及 FDRV 模块，
覆盖挂起期间禁止重新启动定时器、同步等待已出队回调、总线恢复后重新排程、
重复撤销和真实错误分支。第三轮干净安装 `r20261203.152223` 的启动和 3 小时 25 分钟
复查均没有再发生该定时器报错，`mmc2` 错误计数均为零。

### FDRV 重新上电时应用最新监管域

第三轮干净安装在 6.470528 秒开始关闭 Wi-Fi，7.477516 秒唯一一笔被拦截的
固件消息明确为 `ME_CHAN_CONFIG_REQ`（`0x1402`，总线状态 `BUS_HOLD_ST`），
8.921967 秒开始重新上电。热点、蜂窝 WAN 与 USB 正常，当前监管域为 CN。
Linux 6.12.94 的 `reg_reload_regdb()` 会重新提交当前监管域，准备根内的
netifd/mac80211 也会在接口启动前按配置提交国家码。因此首个数据库请求已从
initramfs 成功加载时，正常国家码通知仍可能处在 FDRV 探测与重新上电之间。

本地适配沿用内核在 RTNL 下的监管域通知和接口启停顺序。DFS 继续即时更新驱动。
当 FDRV 总线为 HOLD 且 BSP 确认 Wi-Fi 已关闭时，保存 cfg80211 最新国家码，
由原有重新上电流程在开始首个接口前按当前 wiphy 信道标志和功率重新发送配置。
BSP 已上电的超时 HOLD 和 BUS_DOWN 仍走原有发送诊断。厂商自定义监管域模式保留
自身的国家码来源。首次探测只在 HOLD 与下电转换期间持有 RTNL，原有命令清理在锁外。
`mu300-hw` 移除早期数据库缺失时使用的 `iw reg reload`，仍按原顺序绑定接口、
导入配置并启动无线。已保存的国家码仍由 netifd 应用。

增量构建任务 `20261203-185843-f50pro-aic-regulatory-kernel-final-875213` 重新链接了
`aic8800_fdrv.ko`。准备根模块与构建产物的 SHA-256 均为
`6268d871e7585e3dc3ca077cd2c0ebdcae800a50a0a2080e86b1cabd1b3c6d47`，准备根的
`mu300-hw` 与产品源逐字节一致。任务 `20261203-190015-f50pro-aic-regulatory-root-879149`
通过 10 项 SDIO 回归和开机服务回归，覆盖主动下电时多次修改国家码、恢复时应用最新值、
活动状态和 DFS、超时 HOLD 与实际 BUS_DOWN。第四轮干净安装
`r20261203.191032` 启动未再出现对应的固件指令和电源定时器错误，
默认 CN 监管域正常应用，热点启动，`mmc2` 错误计数为零。
其他国家码、主动关闭和重新开启热点的实机路径未在本轮覆盖。

### 高精度定时器告警

本机运行 Linux `6.12.94-u30pro-p1`，在开机后 6093.787657 秒记录级别 4 的
`hrtimer: interrupt took 4285268 ns`。内核在一次 `hrtimer_interrupt()` 内连续
三次重设下一时钟事件失败后，延后安排下一次事件，并用 `pr_warn_once()`
报告进入处理程序以来经过的约 4.285 ms。复查至开机后 8923 秒，
`/proc/timer_list` 的八核累计约 284 万次事件，只有 CPU0 的 `nr_hangs` 为 1，
`max_hang_time` 正好是 4285268 ns。

告警前 0.526 ms 有 SIPA 定时器回调报告资源尚未就绪，后 2.486 ms 有 SIPA
准备挂起并切到单队列的信息。保留的日志中有 195 次这两条 SIPA 消息在 5 ms 内相继
出现，未取得此次中断的回调调用链或逐项耗时，无法据此确定根因。本轮仅只读采样，
保留现有时钟和 SIPA 驱动实现。

## MU3356 蜂窝通话音频移植

同一台 F50 Pro 在原厂 Android B28（Linux 6.6.98）下注册
`sprdphone-sc2730` ALSA 声卡。原厂 `/proc/asound/pcm` 可见以下 PCM，
控制面同时提供 `VBC_DSP_VOICE_CAPTURE_TYPE` 和
`VBC_DSP_VOICE_PCM_PLAY_MODE`。

| PCM 编号 | 原厂名称 | 用途 |
| --- | --- | --- |
| 5 | `FE_ST_VOICE` | 通话场景 |
| 9 | `FE_ST_VOICE_C` | 通话音频采集 |
| 18 | `FE_ST_VOICE_PCM_P` | 通话音频回放 |

Linux 6.12.94 的语音实验配置使用 ZTE 公布的 MU5358 6.6.46 源码中
Qogirn5/UMS9632 的 Lark 音频驱动。归档来源、SHA-256 和导入文件的
校验值记录在 `platforms/ums9632/audio-source.json`。声卡、路由、codec、
PCM 和 DSP 传输与电源驱动按模块编译，沿用 MU3356 自身的设备树和 DSP
固件。初期以独立试验包交付。

离线检查了本机 Android 槽备份中的 `vendor_boot`。其中的基础设备树
包含声卡、Lark 音频组件和 DMA 控制器。普通 PCM 组件及后端 DAI 引用
`agdsp-power-domain`，因此实验配置启用 Linux 通用电源域支持。
该机两个 `l_agdsp` 槽的分区镜像各 15 MiB，均有 AVB 尾部，记录的
原始内容各 14,029,888 字节，能放入原厂设备树预留的 14 MiB 音频
DSP 内存。核对备份中的原厂 `audio.primary.ums9632.so` 后，确认其
`agdsp_boot` 按 `stop → agdsp → start` 操作，文件从偏移 0 开始，
按驱动 `ldinfo` 报告的长度分块传输。首轮实验按这套顺序从实机
确认过的 Android 槽读取分区，下文记录了复位及直接装载驱动的对照结果。

在登记的 Linux 构建环境中编译包含通话音频的产品内核：

```sh
python3 tools/build-release.py run --profiles f50pro-6.12 --label f50pro-kernel -- \
  python3 tools/u30pro-build.py kernel --jobs 12
```

日用完整包包含通话音频模块、ALSA 工具和手动诊断命令，使用常规的
`tools/build-release.py build` 入口。组包校验模块与内核的匹配关系，开机由常规
基带服务维持通话控制，音频诊断按需加载驱动。

早期 SIP、Asterisk 和语音信箱实验保存在 `d30d3a36`。当前分支
用本机 ALSA 命令验证 DSP 和通话 PCM，见[音频试验流程](#本机音频试验流程)。

首个语音实验整包已在这台 MU3356 上从 Android 干净安装。只读系统、独立
数据层及蜂窝联网正常。手动加载 `sprd-dma` 时内核发生异步 SError，
设备自动重启并恢复 OpenWrt。当时尚未写入 DSP 固件，也未拨打电话。
完整的崩溃栈包含 `sprd_gate_enable → regmap_mmio_read32le`，与
原厂设备树里音频 DMA 时钟提供者的读改写操作一致。从该整包提取的
模块反汇编也显示，`sprd_dma_probe+0x27c` 是 `clk_enable()` 的返回位置。
结合原厂驱动的运行时电源顺序，实验内核
将 Qogirn5 上使用 UMS9632 音频时钟的 DMA 控制器保持在挂起状态，
等实际申请通道才开启时钟和中断。初版实验分别验证了 DSP 固件传输和
DMA、ALSA 驱动注册。

随后使用相同 Image 的临时模块完成复测。两组 DMA 控制器均绑定，
空闲时保持挂起，启动 ID 及蜂窝连接保持正常。原厂 Android B28 的
`audio-codec.ko`（SHA-256
`f0a5aef5b2c3bfd4469bfa8eb6749fa02f5ecf7e382da4d0dcfd2bfbf6eeff8f`）
只查找 PMIC、PMU 与 `aud-aon-regs`。移植驱动按这三项绑定后，
OpenWrt 注册了 `sprdphonesc2730` 和 PCM 5、9、18。

原厂 Android B28 播放静音后可观察到 DSP 的正常应答。切回 OpenWrt 后，
沿用开机时已经准备好的 DSP，驱动成功发出初始化请求并收到应答。
即使保留已有映像，执行 `stop → start` 也会使应答消失。直接重启
OpenWrt、只装载驱动再次收到应答。实验版以这条路径启动音频，使用
`prepare-audio` 加载驱动。SIP 网关在拨号、接听前需要 PCM 和
`/sys/devices/platform/audiocp_boot/ipc_ready`，后者确认 DSP 的两个
队列位置都比驱动绑定时有所推进。这一阶段验证了 DSP 应答和 PCM 注册。
最终实验包中的 DMA、codec 和音频通信模块通过实机临时装载验证。
正常重启后 `prepare-audio` 返回成功，`ipc_ready` 为 1，蜂窝联网正常。
正常关机后重新接电，OpenWrt 从默认槽启动。临时装载同一组模块后，
DSP 回复了两条初始化请求，`ipc_ready` 为 1，声卡和 PCM 5、9、18
全部注册。蜂窝 WAN 在装载前后均在线。
在 F50 Pro 上用回环地址和模拟基带、PCM 重跑了 Asterisk 的认证、SIP
呼入呼出和双向音频回环。

实机 PCM 9 和 18 的 8 kHz 单声道硬件参数已获 DSP 应答。两条 PCM
需要原厂音频路由配置中的 `DSP_VOICE_CAP VOICE_CAP` 与
`DSP_VOICE_PLAY VOICE_PLAY`。启用后，空闲状态可启动两路流，
实际读写返回 I/O 错误。网关仅在接入通话媒体时设置这些控件，
关闭设备后恢复原值。

2026-11-29 在电信 LTE 的逻辑 SIM 2 上接入两次真实来电。临时原生 SIP
分机收到来电，接听后基带进入通话状态，Asterisk 进入 AudioSocket，PCM 9
和 18 均打开。第一次采集返回 `EIO`，Asterisk 等待 2 秒未收到音频后结束
通话。第二次从 SIP 分机主动送出 50 帧合成音，收到的语音帧为 0，采集和
回放均返回 `EIO`，拨号方未听到测试音。日志曾显示采集在 `TRIGGER_STOP`
时的硬件指针仍为 0。结果确认原生 SIP 来电信令和实际蜂窝接听已通过，双向
音频和实机拨出仍待验证。

从原厂 `audio_platform_config_whale.xml` 和 Audio HAL 的 `voice_start_call`
确认，原厂设置 AGDSP 访问和通话路由后，先打开并启动 PCM 5 的采集和回放。
PCM 5 使用 8 kHz、单声道、S16_LE、160 帧 × 2 周期，停止阈值为 `-1`。
PCM 9 使用 8 kHz、320 帧 × 8 周期采集通话声音，PCM 18 使用 16 kHz、
640 帧 × 2 周期回放到上行。SIP 侧仍以 8 kHz 运行，回放前转换为 16 kHz。

按这组顺序和参数用临时原生 SIP 分机复测了实际呼入和回拨。两次都由拨号方
确认听到了 SIP 分机送来的合成短音和自己说话的回声。呼入收到 520 帧，回拨
收到 422 帧，二者都有非静音样本。测试同时补齐了 PCM 5 场景与录放参数，未
单独隔离两项改动。两次通话结束时仍有 ALSA `EIO` 日志。临时分机已关闭，
测试未保存通话音频。

2026-11-30 单独验收外拨。使用外置 SIM 1（IMEI 2）的电信卡和同一测试号码，
OpenWrt 的 SIP 外拨与经现有 AT owner 的直接外拨均收到基带的 `Call rejected`。
原厂 Android B28 使用同一张卡拨到该号码，通话进入 `ACTIVE`。随后临时跟踪
原厂 RIL 的 `at_send_command`，确认普通 IMS 语音外拨使用 `ATD+86…;`，
号码未去掉国家码。测试结束后移除跟踪点，记录中省略电话号码。
返回 OpenWrt 的热重启到达 `switch-root`，但管理连接未恢复，设备回到 Android。
重试进入芯片故障转储模式，随后仍回到 Android。正常关机、断电 20 秒后的
一次性 OpenWrt 启动同样短暂枚举了 OpenWrt USB，随后进入故障转储并回到 Android。

### 音频初始化日志

同机原厂 B28 设备树和 OpenWrt 运行树的 `agdsp-power-domain` 都声明了
AGCP AHB、PMU APB 和 AGCP GLB，均未声明 AUDCP 时钟、DVFS 和 APB 的三个
可选 regcache 映射。驱动跳过未声明的可选项，必需或已声明的映射查找失败时
保留原错误码。

`BE_VBC_DA0_CODEC` 的 CPU 和 codec 分别绑定 Lark 后端 DAI 和 PMIC codec。
`audio-platform` 和 `audio-codec` 都依赖 `audio-card`，因此声卡探测可能先于
codec 注册。驱动通过 `dev_err_probe()` 记录 `-EPROBE_DEFER` 的等待原因并交给
内核重试，配置和注册错误仍报错。原日志中外置 PA 的 `-22` 来自未声明的
`sprd,spk-ext-pa-info`，空接收缓存来自 DSP 消息的非阻塞读取，两类均为
INFO。

本轮已编译 Linux 6.12.94 和配套模块。14 项模拟检查覆盖可选或必需 syscon、
延迟探测和真实解析错误，7 项音频诊断回归通过。干净安装
`r20261203.140056` 后，原有可选 syscon 和 DAI 延迟探测错误日志已消失。
`check-audio probe` 确认 `ipc_ready=1`，PCM 5 的采集和回放以及 PCM 9、18
均已注册。

这次探测仍有 120 条成功填充共享块接收描述符的错误级日志、SIPC 创建成功、
codec 寄存器偏移和三条普通录音 IRAM 缺省。原厂 B28 基础设备树和 OpenWrt
运行树的 `audio-mem-mgr` 均声明 DDR32 DMA，均缺省三项普通录音 IRAM。
F50 Pro 的 N5 音频平台编译为默认使用 DDR。SharkL5 解析器只读取已声明的
这三项 IRAM，解析失败仍报告属性名及错误码。

收发描述符及 codec 寄存器偏移改为 DEBUG，描述符日志省去内核虚拟地址。
SIPC 创建成功改为 INFO，非阻塞清队列的空读和逐次接收跟踪改为 DEBUG。
接收的其他错误、命令重试耗尽、共享内存分配和映射失败仍报错。
同期的两条 BE DAI 日志来自禁用的 USB 音频 offload 注册桩。

完整编译核对了 261 个配套模块的内核版本、变更源码回执和两个更新后的音频模块。
11 项定向模拟检查和 7 项音频诊断回归通过，见
`20261203-143647-f50pro-audio-vendor-log-kernel-790270` 和
`20261203-143834-f50pro-audio-vendor-log-verify-794260`。第二轮干净安装
`r20261203.145216` 后，上述共享块、codec、IRAM 和 SIPC 错误级别日志消失。
`check-audio probe` 再次确认 DSP 响应，PCM 5 采集和回放、PCM 9 和 18 均就绪。

第二轮的声卡初始化仍出现两条 BE DAI USB offload 注册桩日志、一条 ALSA
driver 截断提示和三条旧功放节点的 `unknown pin`。BE DAI 使用与 offload API
一致的编译选项决定是否注册两个回调。F50 Pro 的 offload 保持关闭。

原厂 B28 与 OpenWrt 设备树的声卡名均是 `sprdphone-sc2730`。ALSA 的
`driver[16]` 包含结尾的 NUL，原有自动截断对外提供 `sprdphone-sc273`。
板驱动显式提供相同的 driver 值。原内核命名代码验证了修复前后的 shortname、
longname 和 driver 逐字节一致。ALSA ID 仍由相同的 shortname 生成。

两棵设备树均以 `HP Pin`、`SPK Pin`、`EAR Pin` 连接 codec 和板级端点。
原厂 B28 的 `audio-card.ko` 保留三项 `inter HP PA`、`inter Spk PA`、
`inter Ear PA` 名称，其 `audio-codec.ko` 以及当前 UMP9650 codec 图均没有
对应节点。声卡现在先在原 ASoC API 搜索的同一 DAPM context 中查找同名节点，
存在时才设置原有的 `ignore_suspend`。外部功放的板级控制和挂起设置沿用原路径。

USB offload 两种配置、ALSA 字节级兼容、DAPM 节点缺省及同名场景的离线检查
通过。最终 Image 和 261 个配套模块通过核对，7 项音频诊断回归通过，见
`20261203-151544-f50pro-asoc-init-final-kernel-837457` 和
`20261203-151638-f50pro-asoc-init-final-verify-841420`。第三轮干净安装
`r20261203.152223` 复查时上述六条报错均未再出现，ALSA driver 和 ID 与刷机前
完全一致，DSP 响应且四个 PCM 已注册。本轮未做实机挂起或通话音频测试。

### 本机音频试验流程

早期音频试验包使用 `-audio-trial` 标记。以下手动流程同样适用于当前日用包。

- `/usr/libexec/f50pro-audio/check-audio probe` 加载音频模块，等待原厂
  DSP 实际应答，并检查 PCM 5 的两路及 PCM 9、18 是否注册。重启及断电后
  各做一次，记录 DSP 就绪和模块加载错误。
- 已通过既有 AT owner 确认测试通话进入 `ACTIVE` 时执行
  `/usr/libexec/f50pro-audio/check-audio echo --seconds 6`。它保存混音器当前值，
  依次启动 PCM 5、打开 PCM 9 采集和 PCM 18 回放，然后送出一声提示音、留出说话时间，再用两声短音提示回放。
  采集全程在内存中，完成或失败后关闭流并恢复混音器。通话的接听与挂断由
  实机验收时单独控制。
- `python3 -B openwrt/tests/f50pro-audio.py` 用模拟设备验证 DSP 就绪、
  路由顺序、音频转换、短读和静音后的清理。软件录放回环可在 ARM64
  OpenWrt 中用 ALSA 文件设备验证。

初期四项模拟回归通过。ARM64 OpenWrt 容器中的实际 `arecord` 和
`aplay` 用文件 PCM 验证了 8000 个输入样本和 16000 个输出样本的逐项对应。
音频试验 ZIP 已校验签名、SquashFS 中的诊断文件、ALSA 工具和编译模块摘要。

刷入音频试验包后，在逻辑 SIM 2 上通过现有 AT owner 接听实际蜂窝来电。
首轮使用 3 秒采集，用户只听到提示音。复测将采集延长至 6 秒并以 20 ms
分帧连续回放，用户确认听到两段提示音和自己的回声。设备读取了 48000 个
8 kHz 样本，回放其中 5.5 秒。通话正常结束，采集内容留在内存。
结果验证此次来电的双向音频，首轮没听到回声的具体原因未单独隔离。

下一层可以是通过 USB 或局域网连接的原生客户端。先用本机回声证明媒体链路，
再由独立的蜂窝控制负责来电和挂断，并根据客户端形态选择媒体传输。
从 Android 只读校验 `system.squashfs`，摘要与该机原安装包的校验记录及分区内
启动元数据一致。现有记录未捕获故障触发点，OpenWrt 外拨复测暂停。

经用户授权，从 Android 用已验签的 `r20261128.112419` 语音实验整包干净重装。
OpenWrt 分区、文件系统几何和四个启动镜像回读通过。重启后版本及只读底包
与整包一致，LuCI、SSH 和 Wi-Fi 恢复，Linux 默认启动已确认。语音网关保持
新装的默认关闭状态，旧 FastAGI 密钥已清空。本轮未复测外拨。

## 2026-12-30 LuCI 与 Tailscale Serve 共用 443

MU3356，OpenWrt 25.12.5，Tailscale 1.104.7。uhttpd 默认占用 IPv4 和 IPv6
的通配 443，导致 tailscaled 的 localListener 反复绑定失败。本机通过 Tailnet
地址访问 Serve 时收到 LuCI 自签名证书。

F50 Pro 构建时在 uhttpd 主实例启动逻辑中，将默认的两个 HTTPS 通配监听
分别展开为 LAN 当前的 IPv4 和 IPv6 地址。procd 监听 lan 接口事件并重载。
LAN 尚未就绪时暂不绑定对应的 443。显式地址、其他端口、其他实例及 HTTP
配置保持原样。UCI 仍显示原通配值，实际监听以 netstat 或 procd 参数为准。
从 Wi-Fi 中继上游等非 LAN 地址访问管理页时，不再提供默认的 LuCI HTTPS。

USB 热部署后，Mac 经 LAN 双栈访问 HTTPS 均得到 LuCI 登录页。设备本机以
Serve 域名分别连接 Tailnet 的 IPv4 和 IPv6，证书链和域名校验通过，首页返回
200，未认证的登录页面返回 403 并带有登录表单，与本机 HTTP 行为一致。
重复重载保持监听，未产生新的端口冲突。未切换 LAN 地址或重启实机，地址变化
由离线测试覆盖。未从第二个 Tailnet 节点验证。

## 2026-12-30 重启后的 LAN IPv6 HTTPS

同内核保数据升级后，netifd 已发布 LAN IPv6 前缀，uhttpd 却在接口刚上线时
报告 Address not available。procd 参数含有该地址，但只有 IPv4 套接字成功监听。
在默认 IPv6 通配地址展开时，等待 LAN 地址完成重复地址检测，多个地址共用
六秒等待上限。固件构建同时支持刷新上一版已打补丁的准备根。
实机热部署后正常重启，Mac 通过 USB 的两种地址均可打开登录页。
uhttpd 与 tailscaled 各自监听本机的 IPv4 和 IPv6 地址，未见新的绑定冲突。
