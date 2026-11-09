# F50 Pro OpenWrt

当前 `f50pro-slim` 分支只面向中兴 **F50 Pro / MU3356**，基于 OpenWrt 25.12.5
和 Linux 6.12.94。原仓库为 kanoqwq/u30pro_openwrt；本分支不再提供 U30 Pro 产品构建。

保留蜂窝、短信、流量管理、Wi-Fi 热点与中继、USB 网络、NFC、实体键和 F50 指示灯。
系统采用只读 SquashFS 底包与可写数据层，支持数据层恢复出厂和版本保留。
已删除屏幕、触摸、壁纸、电池页面与历史记录、充电策略，以及 U30 Pro 的卡位表。
底层 USB/Type-C/供电和温控依赖仍保留。

## 源码布局

- `devices/f50pro/`：MU3356 产品配置、网络/USB/基带服务、SIM 接线、按键、灯控及只读系统。
- `platforms/ums9632/`：从 U30 Pro 移植后供 F50 复用的内核、CP/NV/NFC 程序、固件输入及来源回执。
- `rootfs/`、`openwrt/`：沿用 MU300 的网络与调制解调器框架、OpenWrt 集成及 LuCI。
- `installer/`：固定提交的共享安装器子模块；启动模板和槽位仍从实际设备读取。

`/etc/mu300/platform=u30pro`、部分程序和缓存中的 u30pro 名称仍表示已有平台 ABI，
不能简单替换字符串。产品标记和唯一构建目标为 f50pro；保留的二进制与固件来源见回执。
旧 U30 Pro 文档是历史适配资料，不能作为本分支的产品说明。

## 构建

在现有分支检出并初始化子模块后，按照[公开构建指南](docs/BUILD.zh-CN.md)安装依赖：

```sh
git submodule update --init --recursive
sudo python3 tools/build-release.py build --workspace "$HOME/openwrt-build" --jobs 4
```

默认且唯一的目标是 `f50pro-6.12`；显式指定该目标也可以。沿用现有工作区增量构建，
不复制内核树或根文件系统。ZIP 输出到 `release/`。

- [F50 专属化与删除范围](docs/F50PRO-SLIM.zh-CN.md)
- [只读系统与更新](docs/F50PRO-IMMUTABLE.zh-CN.md)
- [中继及出口优先级](docs/F50PRO-RELAY.zh-CN.md)
- [IPv6 上游选择](docs/F50PRO-IPV6-UPLINK.zh-CN.md)
- [F50 适配证据与限制](docs/F50PRO-PORTING.zh-CN.md)

开发设备已有旧版启动验证记录。源码专属化后的新内核与底包需要单独上机验收，
不能把旧版启动成功算作这次删减的启动验证。
