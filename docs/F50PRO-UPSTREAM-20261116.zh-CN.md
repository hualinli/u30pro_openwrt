# F50 Pro 上游更新移植（2026-11-16）

对照来源：kanoqwq/u30pro_openwrt `origin/main`，审查到
`bccba30dda02840f55855fbd29c4be777a4ebe06`（2026-11-15）。上一轮记录见
`docs/F50PRO-UPSTREAM-20261111.zh-CN.md`（审查到 a03a43a）。本轮继续选择性
移植，不整体合并多产品分支，保留 F50 Pro 的 MU3356 卡源、只读系统、无屏幕/无电池
产品形态及双系统启动边界。

## 已移植

- IPv6 入站路由：上游 732931d。SLAAC 前缀在 LAN 使用 metric 128，优先于承载侧
  同前缀的 on-link 路由；默认路由和 link-local 路由不变。`ndp-learn` 启动时
  一次性清理旧版本遗留的 metric 1024 LAN /64 路由，避免不重启的就地更新保留
  过期前缀。带入 `tests/ipv6_inbound_netns.py`、
  `tests/runtime_ipv6_prefix_routes.sh` 及前缀/弃用/NDP 测试更新，路由归属仍由
  `ndp-learn` 和 `unisoc-ra-renew` 各自负责。
- 默认热点国家：上游 bccba30。`hotspot-start`、`mu300-wifi-band` 及 Android
  导入脚本在缺少国家时默认 CN；已保存的国家、信道和带宽不被覆盖。
- 默认 AP 接口绑定：上游 e151955，按 F50 路径适配。出厂无线配置为
  `default_radio0` 增加 `option ifname 'wlan0'`，并新增
  `devices/f50pro/overlay/usr/libexec/f50pro-wifi-ifname`，在 `mu300-hw` 启动、
  首次 Wi-Fi 配置之前只补齐缺失的绑定。自定义接口名、未提交的 UCI 修改和已被
  其他接口占用的 `wlan0` 都会拒绝或保持原样，不会重写密码、信道或带宽。
- `sim_reset` 顺序：上游 949ea8c。先退出飞行模式，再依次恢复模式、功能和射频，
  失败仍如实返回；`mobile-data` 继续保留 F50 的显式 owner-device teardown 语义。
- 数据面/V6 恢复：上游 c83f30a 的共享部分。
  - `pdp-address.sh` 统一解析 CGCONTRDP，区分 IPv4、IPv6 IID 和点分 DNS；
    IPv6-only 授权不再被当作拨号失败。
  - `mobile-data` 使用统一解析，watchdog 以 CGCONTRDP 判断地址变化；查询失败
    只保留现状，不触发重拨；IPv6-only 承载不会被周期性 renew。
  - `mu300cell.sh` 接受 `IPV6`，在 IPv4 为空时只撤销旧默认路由，不安装空地址；
    保留 F50 的 metric 校验、metric 路由和 11 参数监视器调用。
  - `mu300cell-v6.sh` 改用统一解析，替换地址前先上报，成功后删除全部旧地址；
    保留 F50 的 `route_metric`、URC 路径和 RA-first 顺序。
  - `mu300-data-sim` 在显式选卡后按原 autostart 意图恢复数据接口；不会把
    “用户主动断开”改成自动重连。
  - SIPA v3 接收缓冲区修正：失败补货时平衡 skb/DMA 所有权，只在软件环接纳
    成功后发布 DMA 缓冲；保留原有页分配保护、FIFO 几何和电源策略。
  - `cell` 信号解码与 `apn.uc`/`apn.js`/`mu300cell.js` 的 IPv6 选项同步更新。
  - 新增 `tests/test_pdp_ipv6.py`、`tests/test_cell_signal.py`、
    `tests/u30pro_sipa_buffers.py`、SIPA 夹具及对应来源记录。
- NFQUEUE 内核配置：上游 8b61a22/0c99d86。`minimal.config` 打开
  `NETFILTER_ADVANCED`、`NETFILTER_NETLINK_QUEUE`、`NFT_QUEUE`，供 sing-box
  auto_redirect 等 nfqueue 使用；`adaptations.json` 记录原文件及当前摘要。
- 共享安装器：子模块固定到 `57e159c`，公共输入锁同步为该提交的 Windows、
  macOS、Android 三个产物及 SHA-256（`kanoqwq/openwrt-tools` Release）。
  `u30pro-bootstrap.py`/`u30pro-build-all.py` 采纳 a31b2d7，显式指定的已构建
  安装器路径优先，不再拉取尚未发布的锁内 URL。该提交包含 OTA 拼接 CPIO 修复、
  updater 保留和 ZIP 上传准备修正；安装器源码仍只通过子模块提供。
- PMIC Type-C 基址修正：d2a7731 的共享部分。新增
  `include/linux/usb/u30pro-pmic-typec.h`，`sc27xx_typec.c` 依据 PMIC ID 选择
  UMP9360 B000（0x300）或 UMP9651 A001（0x380），读取失败或未知 ID 时保留
  设备树原值。F50 内核配置启用 `CONFIG_UNISOC_USB_SC27XX_TYPEC=y`，因此该修正
  确实进入 F50 构建。未移植依赖电池的 SGM41513 PD9、FGU、sprd_tcpm PD9 和
  充电策略：F50 Pro 无电池，这些不是本产品的硬件语义。

## 明确不移植

- 短信正则过滤器、转发页面整合及 `.lmo` 更新（e0ab898、0e21d3d、c23a2e6）。
- 流量 CSV 页面、RPC、ucode 命令及浏览器测试；本轮只取同一提交的数据面修复。
- `u30pro-ui-feed` 的“屏幕跟随实际数据卡”及 `tests/u30pro_sim_status.py`：
  F50 Pro 无屏幕，不恢复已退役的屏幕状态源。
- U30 屏幕/电池/PD9 页面、文档及安装器产品形态覆盖。
- `699f396` 的独立安装器刷新脚本：本轮直接固定已验证的 `57e159c` 产物，
  不新增发布流程入口。
- 已退役的 MU300/TF 构建入口保持退出状态，不承接上游改动。

## 构建及验证

仍只有 `f50pro-6.12`，使用既有 workspace 和已注册输入。源码清单检查通过：
`minimal.config` 当前摘要 `c7fd3b46…`，SIPA 接收端 `c1e48f77…`，Type-C
`62abe228…`，新头文件 `93f2b560…`。

已在 macOS 主机通过的离线检查：

- `tests/test_pdp_ipv6.py`（6 项）、`tests/u30pro_sipa_buffers.py`（5 项）。
- `tests/test_cellular_mobility.py`（30 项，含保留的 URC、RA-first、metric、
  saved-owner 用例，以及新增 IPv6-only setup/renew/watchdog 用例）。
- `tests/test_data_priority.py`（11 项；仅为无 `setsid` 的主机测试环境增加
  等价 stub，生产脚本不变）、`tests/test_data_events.py`、
  `tests/test_data_sim.py`、`tests/test_wifi_channels.py`、
  `tests/test_cell_signal.py`、`tests/test_ipv6_deprecate.py`。

以下检查需要 Linux 目标环境或 Docker prepared root，本机 macOS 未执行：
`tests/test_ndp_events.py`、`tests/test_ipv6_prefix_routes.py`（宿主 awk/`/proc`
与目标不同）；`tests/ipv6_inbound_netns.py` 与 `tests/f50pro_wifi_ifname.py`
已接入 `tools/test-u30pro-root.py` 的 prepared-root 流程，需在 Linux 构建机
执行。`tests/runtime_ipv6_prefix_routes.sh` 保留为隔离容器内的手工场景，
覆盖范围由 netns 测试承担。

没有操作设备、真实卡或运营商网络，没有刷机、重启、改 IMEI/NV，也没有生成
发布 ZIP。内核 Image 需要包含新的 NFQUEUE 配置和 Type-C 源重新编译，不能把
旧 Image/模块与本次 root 混用；F50 Pro 的 `release_ready` 仍为 false，直至
实机 Wi-Fi 绑定、IPv6-only 承载、来电/短信和数据恢复验收完成。
