# F50 Pro OpenWrt

`f50pro-slim` 是面向中兴 **F50 Pro / MU3356** 的专用下游固件维护分支，基于
OpenWrt 25.12.5 和 Linux 6.12.94。U30 Pro 和 MU300 的上游分支供移植参考，
适用于 F50 Pro 的修复逐项评估后合入。来源和取舍见[上游整合记录](docs/F50PRO-UPSTREAM-INTEGRATION.zh-CN.md)。

保留蜂窝、短信、流量管理、Wi-Fi 热点与中继、USB 网络、实体键和 F50 指示灯。
已删除屏幕、触摸、壁纸、电池页面与历史记录、充电策略，以及 U30 Pro 的卡位表。
底层 USB/Type-C/供电和温控依赖仍保留。

每个版本只发布一份完整安装 ZIP，从原厂 Android 干净安装或重装 OpenWrt。
安装时一起写入只读 SquashFS 和新的可写数据层。恢复出厂清空数据层。
分支不提供 Web 刷写、OTA 或差分更新。

## 源码布局

- `devices/f50pro/`：MU3356 产品配置、网络/USB/基带服务、SIM 接线、按键、灯控及只读系统。
- `platforms/ums9632/`：从 U30 Pro 移植后供 F50 复用的内核、CP/NV 程序、固件输入及来源回执。
- `rootfs/`、`openwrt/`：沿用 MU300 的网络与调制解调器框架、OpenWrt 集成及 LuCI。
- `installer/`：固定提交的共享安装器子模块；启动模板和槽位仍从实际设备读取。

`/etc/mu300/platform=u30pro`、部分程序和缓存中的 u30pro 名称仍表示已有平台 ABI，
不能简单替换字符串。产品标记为 `f50pro`，保留的二进制与固件来源见回执。
旧 U30 Pro 文档是历史适配资料，不能作为本分支的产品说明。

## 构建

在现有分支检出并初始化子模块后，按照[公开构建指南](docs/BUILD.zh-CN.md)安装依赖：

```sh
git submodule update --init --recursive
sudo python3 tools/build-release.py build --workspace "$HOME/openwrt-build" --jobs 4
```

默认且唯一的目标是 `f50pro-6.12`；显式指定该目标也可以。沿用现有工作区增量构建，
不复制内核树或根文件系统。ZIP 输出到 `release/`。

- [从源码生成 Android 重装 ZIP](docs/F50PRO-ANDROID-REINSTALL.zh-CN.md)
- [F50 专属化与删除范围](docs/F50PRO-SLIM.zh-CN.md)
- [只读系统与干净安装](docs/F50PRO-IMMUTABLE.zh-CN.md)
- [中继及出口优先级](docs/F50PRO-RELAY.zh-CN.md)
- [IPv6 上游选择](docs/F50PRO-IPV6-UPLINK.zh-CN.md)
- [F50 适配证据与限制](docs/F50PRO-PORTING.zh-CN.md)

开发设备已有旧版启动验证记录。源码专属化后的新内核与底包需要单独上机验收，
不能把旧版启动成功算作这次删减的启动验证。

## TODO
- [ ] 将标识逐步替换成 F50Pro
- [ ] 将常用设置固化
