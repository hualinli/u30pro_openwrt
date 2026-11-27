# F50 Pro Wi-Fi 中继

在 LuCI「网络 → 无线」扫描并加入上游，保留现有热点，把 Client 接到 DHCP
接口 `wwan` 和防火墙 `wan` 区域。原生页面生成的标准配置由 netifd 和 wpad
直接使用。上游的独立中继页提供扫描、已保存网络和连接状态的快捷操作。

当前完整包通过匹配的 wpad、hostapd-common 和 wifi-scripts 交付 AP/STA 修复。
驱动声明 AP/STA 多信道并发时，热点保留自己的信道，Client 扫描地区允许的各个
频段。热点信标恢复、多 BSS 信道切换及接口复用有离线回归。
上游换信道和跨频段的整机验收仍待新包上机。

## 早期接口创建修复记录

## 来源与范围

补丁基于 OpenWrt v25.12.5 的
[`package/network/config/wifi-scripts/files/usr/share/hostap/common.uc`](https://github.com/openwrt/openwrt/blob/v25.12.5/package/network/config/wifi-scripts/files/usr/share/hostap/common.uc)。
原文件 SHA-256：`8f489d3c4fdde92b6dd027aadffc96880837664f3c2a1b1f6f3aeb9fdd484c0c`。
补丁由上述公开源码生成；设备快照和私有配置不作为生产输入。

原逻辑把 FullMAC 上 operstate=down 的接口当作可复用接口。F50 Pro 上
热点正在启动时也可能是 down，创建 Client 会把该接口改名并切换角色。
结果是上游已经关联、DHCP 成功，但 wlan0 消失，hostapd 持续报信标设置失败。

`openwrt/patches/wifi-scripts-f50pro-vif.patch` 只在产品标识为 f50pro、
实际 phy 驱动为 aicwf_sdio 时不复用接口，使用原有 NEW_INTERFACE 分支。
创建、删除、清理、信道协调仍由 netifd/wpad 管理；未增加常驻进程，
未修改内核、固件或其他产品的运行分支。接口名不假定必须为 wlan1，
标准 LuCI 创建的 phy0-sta0 也适用。

## 构建与检查

正式 UMS9632 构建入口的 `tools/u30pro-package.py finish` 应用此补丁，
与已有 DFS 补丁共用严格上下文应用和源/结果摘要回执。重复组装核对回执，
源补丁或准备根结果变化会明确失败，不能静默接受旧版本。
这属于系统镜像内的受管理补丁，不重编 wpad，也不改变其无线认证 ABI。

`tools/test-u30pro-root.py` 核对补丁及准备根摘要，并从准备根提取实际函数，
使用目标 ucode 执行七种范围分支；模拟外部查询，不接触无线硬件。
完整准备根检查通过后，实机部署同一个准备根文件，备份原文件并核对摘要。
apk 升级 wifi-scripts 可能覆盖该热修文件；后续发布镜像通过构建入口重新收录。

## 配置入口与边界

LuCI 的“网络 → 无线 → radio0 → 扫描 → 加入网络”会生成标准 Client。
不要勾选“替换无线配置”；保留 AP 接入 lan，Client 接入 DHCP 上行网络，
并将上行加入 wan 防火墙区域。手动“添加 → 客户端”则需自行填写 SSID。

此修复只解决两个接口互相占用。蜂窝与 Wi-Fi 的出口优先级、回退、DNS、
IPv6 策略独立管理，不能把“Client 已取得地址”当作手机流量已走 Wi-Fi。
共享单射频下，AP 跟随 Client 实际信道；扫描、重连和切换信道可能暂时中断热点。

此前限定补丁已在本机通过多次重连、无线重载、wpad 重启及短时手机中继测试；
135 秒内完成 83 次下载、82 次上传，报告错误 0 次。还未完成长时间、
多客户端、整机重启、真实上游断电恢复或上游换信道验收。

## 2026-11-09 正式接入与实机部署

- 通过既有 runner 执行 sources、finish、完整准备根检查；七种适用范围、
  原生模块和源摘要检查全部通过。未重编内核、wpad 或整包刷机。
- 先复现用户在标准 LuCI 保存的配置：ap0 保留且未禁用，上游 Client 为
  wifinet1 / phy0-sta0，原 helper 却占用了 AP 接口，只剩 Client。
- 部署前备份原 helper 和四份配置，预置失败限时回退；部署正式准备根中
  经过摘要校验的 helper，重载无线服务。无线、network、firewall、dhcp
  字节内容前后一致，boot ID 未变；验收通过后撤销回退并清除临时目录。
- AP 恢复 ENABLED，wlan0/AP 与 phy0-sta0/Client 同时存在；两者实际信道
  均为 149，Client 取得 DHCP 地址，信号约 -36 至 -37 dBm。
  经 Client 到上游网关 ping 3/3 成功；独立复查三次均保持共存和同信道。
- 设备与准备根的 helper SHA-256 均为
  `1ceec3ce4abafe9680c4a19969d88c343362030d982b3719b2623dfe9a180ee1`。

本轮没有再做手机吞吐或整机重启测试，也没有修改出口优先级；蜂窝仍为默认
出口，因此本轮证明标准 LuCI 配置下 AP/Client 共存恢复，不代表已验收所有
客户端流量经 Wi-Fi 转发。私有备份和原始日志保存在开发机，不提交仓库。

## 简单的 Wi-Fi 优先模式

用户选择不做上游互联网健康检查，不新增自动扫描、探测或切换服务。
采用标准 IPv4 路由优先级：现有 wwan metric 40，蜂窝 wan metric 100；
Wi-Fi 仍连接但不能上网时，用户自行断开 Client。手动断开后其路由撤销，
新 IPv4 连接使用蜂窝；重新连接后新连接再优先 Wi-Fi。已有 TCP 会话不保证迁移。

初版 IPv6 保留蜂窝路径；下述验收记录对应这一阶段。后续已加入
[原生 IPv6 上游选择](F50PRO-IPV6-UPLINK.zh-CN.md)：Wi-Fi 获得可用默认路由时
优先使用，否则使用蜂窝。DNS 继续使用 netifd/dnsmasq 的原生管理。

蜂窝地址采用 external 所有权，故 `mu300cell.sh` 的内核默认路由必须显式使用
公共 UCI `metric`，并将其传给同一所有者的 `mu300cell-v6.sh`，供 IPv4 地址
变化时继续使用。运行归属记录同时保存本次 setup 的 metric；teardown 使用
旧 setup 的值清理，不能误用已经修改的新配置。旧两行归属记录按原 metric 0
处理；没有配置 metric 的其他机型仍使用 0，不改变其默认优先级。

F50 Pro 构建的既有首启脚本设置 wan metric 100；不复制一份网络配置，也不
改写底包中作为源校验基准的公共配置。已安装设备则通过 UCI 保存相同设置。
测试覆盖 setup、两种 PDP 类型、带优先级的地址更新、旧/新格式 teardown；
准备根检查同时核对两个协议脚本，防止仅部署设备热修而遗漏构建输入。

通用 metric 不在 netifd 传给协议的 JSON 参数中，setup 使用现有 UCI 库读取
同一份网络配置。普通 network reload 也不会重启运行中的协议监控器；部署
这个热修时需要通过原 netifd 管理流程重新启用蜂窝接口，不能只改变页面显示。

本轮 23 项移动更新回归、完整准备根检查和真实目标 UCI metric=100 读取均通过。
两个早期实机尝试未完成，已恢复原脚本和配置；最终版本曾在上传临时文件时遇到
USB 管理连接中断，未在中断前替换系统文件。用户重新上电后完成以下验收：

- 部署正式准备根中经摘要核对的两个协议脚本，保存 wan metric 100，并通过
  原 netifd 流程重新启用蜂窝接口；运行归属记录第三行确认为 100。
- 上游已连接时，LAN 来源的 IPv4 公网路由选择 Wi-Fi；手动断开 Client 后
  选择蜂窝，热点仍 ENABLED；重新连接后再次选择 Wi-Fi，热点正常。
- 使用 USB LAN 客户端访问公网 HTTP，收到 301 响应；专用转发计数显示该次
  请求经 Wi-Fi 发出，蜂窝对应计数为 0。新域名 DNS 查询收到有效 NXDOMAIN，
  输出计数为 Wi-Fi 1 包、蜂窝 0 包；解析文件中的 Wi-Fi 服务器排在蜂窝之前。
- IPv6 仍只有蜂窝默认路由，符合用户接受的混合出口方案；没有新增 IPv6 接管。
- 本次部署内 boot ID 未变，无线、firewall、dhcp 配置均与部署前一致；
  network 仅新增 wan metric 100。原脚本和配置备份保留在开发机私有目录。
  失败回退已撤销，临时上传目录和验证计数表已清除。

源码提交为 ec29e2a。没有重编内核、刷写整包或增加常驻服务。当前修复位于
可写层，后续底包构建会收录；未再次重启验收新优先级，也未重测手机吞吐。
