# F50 Pro 只读系统和干净安装

F50 Pro 的完整安装 ZIP 同时包含只读 OpenWrt 和与它匹配的内核。在 F50 Pro
原厂 Android 中用安装器首次安装，或选择干净重装。重装会替换整个
`mu300root` 文件系统，原有 OpenWrt 的配置、账号、插件、数据层和旧底包均不会迁入。
重装复用已有分区，保留原厂 Android 用户数据和 NV。

只读布局源自旧款 F50 的 `f50clean`（提交 `251d3d2`）。MU3356 的版本加入本机
三镜像启动适配及镜像和内核摘要校验。
[f50clean 镜像式启动实现](https://github.com/AgentFan0315/f50-openwrt/commit/251d3d2)

## 存储和启动

```text
mu300root（ext4）
  f50pro-system/
    state                         当前底包和数据层
    releases/s-<SHA256>/
      system.squashfs              只读底包
      manifest.json               型号、大小、镜像及关键文件摘要
      boot                        内核版本、内核摘要、镜像摘要
    data/d-<代号>/upper            本次安装的配置、插件和文件
    data/d-<代号>/work             OverlayFS 工作目录
    device/vendor/                安装时从原厂 Android 提取的本机固件
  openwrt/                        启动修复用的身份标记和模块证明
```

启动时校验型号、完整镜像摘要、内核版本和精确内核摘要。内核以只读方式挂载底包，
再用 OverlayFS 合并数据层。`/rom` 是底包，`/overlay` 是数据层。原厂固件单独
只读挂载在运行系统中。底包校验或挂载失败时，启动进入原有恢复路径，可回到 Android。
用本次安装的同一个完整包可以再次干净重装。

## 构建和分发

按 [公开构建指南](BUILD.zh-CN.md) 安装依赖并构建完整 ZIP。构建机使用
`squashfs-tools` 对正式根目录生成底包并做真实只读试挂载，ZIP 内校验绑定到
同包的规范 boot。安装器按目标设备模板和槽位构造原生三镜像。

F50 Pro 的内置 cfg80211 在内核安排 initramfs 解包之后、普通设备初始化之前
提交首次监管域请求。规范 boot 从准备根复制 OpenWrt `wireless-regdb` APK
安装的 `lib/firmware/regulatory.db`，复制前核对文件归属和内容；Android 和桌面
安装均将此文件随初始 ramdisk 传给内核。开机时由 netifd 应用无线配置的国家码。
仅修补 initramfs 的离线工具会保留已安装的数据库和内核。旧版需要更新内核和
ramdisk 时，使用包含两者的完整安装包。

发布包提供 Windows 和 Apple Silicon 的控制台安装启动器与 Python 入口。
设备网页没有固件上传、在线升级、系统补丁和旧配置恢复。新版本通过完整 ZIP 重装。

## 恢复出厂

```sh
firstboot -y -r
```

正常启动只读系统后执行。下一次启动会清空数据层，回到当前安装版本的初始配置。
当前底包、本机固件、Android 分区和 NV 保留。此操作会删除 OpenWrt 中新增的插件、
SSH 主机密钥和自定义配置。需要换版本时使用对应的完整安装包。
