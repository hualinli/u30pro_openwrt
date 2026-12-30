# F50 Pro OpenWrt 完整安装包

适用于 ZTE MU3356 / F50 Pro（UMS9632），不是旧款 F50 或 U30 Air。
与 U30 Pro 共用原生启动适配器和 MU300 的分区安装流程；F50 Pro 使用独立
卡板映射与指示灯配置，无屏幕、无电池，不启动相应服务。

## 安装

已有 OpenWrt 分区且安装了支持本机重装的 Android 管理面板时，可以切回原厂 Android，
在面板「系统」页上传完整 ZIP。面板验签后输入「清空 OpenWrt」，写入回读通过后重启。
此方式需要使用已配置的发布签名密钥生成的包。

把 ZIP 完整解压到新目录。电脑需要 Python 3.10 或更新版本，以及 LZ4。若电脑没有 `lz4`
命令，可在所用 Python 环境运行 `python -m pip install lz4`（Windows 则用
`py -3 -m pip install lz4`）。Windows 打开 `launchers/start-installer.cmd`，
Apple Silicon 在终端运行 `sh launchers/start-installer.sh`，这两个平台的 ADB
随包提供。其他电脑可在安装 ADB 后运行 `python3 OpenWrt-Installer.py`。

将 F50 Pro 启动到原厂 Android，开启 root 和 ADB。在安装菜单中选择首次内置安装，
或选择干净重装已有的 `mu300root` 分区。干净重装替换整个 OpenWrt 文件系统，
清空配置、密码、插件和旧镜像，同时保留 Android 数据和 NV。首次安装优先使用
现有未分配空间，其余方案在确认前显示对 Android 分区的影响。

安装完成后按提示重启，直接进入配套的只读 OpenWrt。每个版本使用一份完整 ZIP
从 Android 安装。

Android 与 Linux 槽动态识别。安装器读取本机启动模板，构造另一槽的
boot、vendor_boot、init_boot，保留 vendor_boot 内的本机 DTB，并同步本机 BSP 和 DTBO；
写入回读通过后才修改启动选择。不要直接刷包内 boot-linux.img，
它是未绑定具体设备模板的安装器输入，也不要直接作为 Magisk 模块刷入。

## 首次进入

- 管理地址 192.168.126.1，账号 root，初始密码 root。
- 默认热点 F50Pro-OpenWrt，默认密码 openwrt1234。
- 卡位根据 MU3356 的 board_id 映射，不按运营商名称猜测。
- 原厂外置 SIM 1 对应 IMEI2，外置 SIM 2 对应 IMEI1；看板按实际卡源显示。
- 双卡双待默认关闭，可在“蜂窝 → SIM 卡管理”更改并保存射频及卡源组合。
- 默认实体按键无动作，可在设备管理中设置短按和长按功能。
- 此固件关闭 NFC 配网，设备管理和按键动作中没有 NFC 开关。
- 默认 Wi-Fi 灯绿色表示 2.4 GHz、白色表示 5 GHz；颜色与亮度可在 LED 设置调整。

## 通过 Tailnet 域名访问 LuCI

在 F50 Pro 的 LuCI 登录 Tailscale。首次登录会传入已保存的 Tailscale 主机名，
默认是 `f50pro-openwrt`。在 Tailnet 管理后台的 DNS 页面开启 MagicDNS
和 HTTPS Certificates。[Tailscale HTTPS 证书说明](https://tailscale.com/docs/how-to/set-up-https-certificates)

通过 SSH 登录 F50 Pro，在设备上启用 Serve：

```sh
tailscale serve --bg --https=443 http://127.0.0.1:80
tailscale serve status
```

在同一 Tailnet 内有访问权限的设备上打开命令返回的完整 `https://…ts.net/` 地址。
Serve 使用域名证书处理 HTTPS，并把请求转给 F50 Pro 本机的 LuCI。
客户端开启「使用 Tailscale DNS」后可用 MagicDNS 解析完整域名。如果关闭了这个选项，
可手动把域名映射到节点的 Tailnet IP，浏览器仍使用完整域名访问。
[Tailscale MagicDNS 说明](https://tailscale.com/docs/features/magicdns)

`--bg` 将 Serve 设置保存在 Tailscale 的设备状态中，服务或设备重启后会自动恢复。
关闭此 HTTPS 入口可执行 `tailscale serve --https=443 off`。
[Tailscale Serve 命令说明](https://tailscale.com/docs/reference/tailscale-cli/serve)

## 自定义短信转发脚本

通过 SSH 创建 `/etc/sms-forward.d/` 目录并设为 `0755`。把脚本放进去，
例如 `notify.sh`，设为 `root:sms-forward`、权限 `0640`，推送密钥可以写在脚本里。
在 LuCI 的「蜂窝 → 短信转发」选择「自定义脚本」，填写 `notify.sh` 并保存。

每次投递时，脚本从标准输入读取一个 JSON 对象。`text` 是短信正文，`from` 是发件人，
`sim` 是卡槽（1 或 2），`time` 是短信时间。`kind` 区分 `sms`、`test`（发送测试）
和 `call`（启用来电提醒时）。可以用 `jsonfilter -e '@.text'` 读取正文。
在脚本内等待各个推送命令结束，全部成功后返回 0。15 秒内没有结束会显示超时。
配置页的投递记录只显示结果。

同时转发到 Bark 和 ntfy 可使用仓库里的
[`tools/sms-forward/bark-ntfy.sh`](../../tools/sms-forward/bark-ntfy.sh)。复制同目录的
`bark-ntfy.example.json` 为 `bark-ntfy.local.json`，填入推送地址与可选的 ntfy Token。
配置文件已加入 Git 忽略规则。将脚本和配置放入 `/etc/sms-forward.d/`，两份文件设为
`root:sms-forward`、`0640`。在 LuCI 选择自定义脚本并填写 `bark-ntfy.sh`。

## 版本信息

包内 `docs/KERNEL-BUILD.json` 和 `docs/HARDWARE-RUNTIME.json` 记录配套内核与硬件
运行时。其中 u30pro 是共享平台接口名称，设备标识为 f50pro。

## 保留数据升级内核（实验性）

仅限相同内核版本号的 F50 Pro 补丁升级。请从可信来源取得完整安装包，在原厂 Android
开启 root 和 ADB 后使用电脑安装器的「保留数据升级内核和只读系统」，也可以运行
`python3 OpenWrt-Installer.py --upgrade-kernel`。若没有这一项，请停止操作。
**干净重装和 Android 面板重装都会清除 OpenWrt 数据。**

电脑上需预留至少整个 OpenWrt 分区的容量，另加启动备份和临时文件空间。
备份包含密码、密钥和已删除文件的残留数据，请使用受保护的本地目录。
可用 `--backup-dir` 指定备份位置。确认前请核对设备和目录。
写入期间保持供电和 USB 连接。按照成功提示选择启动方式。内核摘要相同时，
安装器只更新系统底包和选择记录，请从菜单选择「临时启动 OpenWrt」或运行
`python3 OpenWrt-Installer.py --boot-openwrt`。更换内核时，成功后手动重启。
进入 OpenWrt 后检查网络、插件和账户。
旧数据层中的文件仍会覆盖新底包同名文件。升级不会自动检查所有插件的兼容性。
若写入中断或启动失败，请保留备份和现场，回到 Android 进行人工恢复，不要重装。
从 OpenWrt 切回原厂系统可能改变默认启动项。临时启动通过后，请核对默认启动项。
升级前手动部署的系统脚本仍可能覆盖新版本，请先比对文件再决定是否保留覆盖。
