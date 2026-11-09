# F50 Pro AP + Client 接口创建修复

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

2026-11-09：本轮正式构建和 LuCI 已保存配置的实机部署结果待下述验收记录补充。
