# AIC Client 的标准无线状态修复

2026-11-08；F50 Pro 真机验证，使用 AIC8800 的 U30 Pro 共享构建路径。

## 问题与处理

设备按上游 MAC 单独 GET_STATION 可返回信号和速率，但批量 station dump
没有 STA 对端数据，导致 iwinfo/rpcd/LuCI 的 Client 信号、质量、速率为空。
同时 iwinfo 优先用 GET_INTERFACE 的本机 MAC 填写 BSSID，错误地把 STA
自身地址显示为上游地址。

`openwrt/patches/iwinfo-aic-station.patch` 只对实际驱动为 aicwf_sdio 且
模式为 Client 的接口选择新查询路径：读取扫描缓存中 ASSOCIATED 的上游
地址，以该地址单独请求 GET_STATION。支持实际接口名及 phy/radio 别名，
不触发主动扫描；未关联时返回缺失数据/空关联表，不回退为本机 MAC 或
伪造 0 dBm。AP、其他驱动保持原逻辑。

修的是 libiwinfo；没有修改内核、无线固件或 LuCI 页面。运行信道原本就由
标准接口返回，配置里的信道仍作为用户保存的偏好，不随运行状态自动改写。
此 iwinfo 补丁不包含 common.uc 接口复用修复，不能单独据此宣布
AP+STA 并发问题已修好；后续独立接入及实机结果见
[F50 Pro 中继修复](F50PRO-RELAY.zh-CN.md)。

## 可重复构建与安装

工具链为 SHA-256 固定的 OpenWrt 25.12.5 SDK，首用约下载 247 MiB，缓存
位于 `{workspace}/cache/openwrt-sdk-25.12.5`。SDK 自带固定 base feed 提交，
脚本另外核对 libiwinfo 源提交 f5dd57a84cc31a403a1383dd14944fa2e2b5824a
及源码归档摘要。没有使用设备上的旧二进制作生产输入。

通过已有工作区锁和日志入口执行：

```sh
python3 tools/build-release.py run --workspace /path/to/openwrt-build \
  --profiles f50pro-6.12 --label iwinfo -- python3 tools/u30pro-iwinfo.py
```

输出在 `{workspace}/artifacts/u30pro-iwinfo/`：补丁 APK、从同一公开版本源码
构建的原版回退 APK、从补丁 APK 实际解出的库及输入/文件摘要回执。
APK 打包会精简 ELF，因此核对最终安装文件，不使用 staging_dir 中未精简
的开发库作运行产物回执。包名/ABI 保持 libiwinfo20230701，补丁修订号 r102（此前为 r101；本次修正 BSSID 别名重复解析）。

`tools/u30pro-build-all.py` 编译该组件；`tools/u30pro-package.py sources`
通过 apk 安装已验证的本地包并写入构建回执。原版回退包不装进固件。
准备根检查会拒绝缺失/过期回执或库摘要不符。源补丁、编译器入口或产物变化
均不能复用旧回执，未连接设备的离线构建不会声称完成硬件验证。

实机可通过 apk 安装此 ABI 兼容包，然后重载 rpcd；无需重编内核、刷写启动
分区或重启无线。rpcd 重载可能需要重新登录 LuCI。回退使用保留的原版包，
安装前可先通过 apk 模拟事务确认仅变更这一库。临时目录里的手动库副本
仅用于诊断，正式替换由 apk 维护文件归属及安装记录。

## 本机验证

- 2026-11-09 完成 `sources`、`finish` 和完整准备根检查；准备根内已安装库
  与最终 APK 的摘要及输入回执一致。5 项产物校验测试和 24 项公共构建测试通过。
- 修复前标准接口：Client 已连接，但信号/质量/速率为空，BSSID 为自身 MAC。
- 临时目录先加载新库：Client 信号约 -36 dBm、TX 协商速率约 1200.9 Mbps、
  正确上游 BSSID、关联表非空；AP 端仍正常。
- apk 模拟及实际事务只升级 libiwinfo20230701；重载 rpcd 后标准 iwinfo
  和 LuCI RPC 均得到这些字段。安装阶段 boot ID 与两个无线接口未改变。
- 使用长度合法但不存在的 SSID 做断开验证：未关联时信号/BSSID 缺失、
  关联表为空；恢复原配置后重新连接并返回真实统计。四份无线/网络配置
  经核对恢复，原版包降级模拟只涉及该库。
- 上述协商速率不是实际吞吐率。没有据此声称修复公网 HTTPS 超时或验证
  其他型号硬件；U30 Pro 的共享分支仍需该型号实际验收。

原始设备日志及备份不提交仓库；开发机私有目录保留安装前库、包和完整回执。
