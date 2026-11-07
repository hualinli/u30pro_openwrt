# F50 Pro 只读系统与独立数据层（root-v1）

此实现只针对 MU3356/F50 Pro，沿用现有 mu300root ext4 容器和原生三镜像启动。
不重新分区、不格式化、不改 Android 用户数据或 NV。代码和 Linux 隔离测试不等于
设备已经采用此布局；现有设备需要经过单独确认的迁移验收。

## 存储与启动

```text
mu300root（原有 ext4 容器）
  openwrt/                         保留的可写旧系统，用作首次迁移回退
  f50pro-system/
    state                          原子发布的当前/旧版及其数据代号
    releases/s-<完整 SHA256>/
      system.squashfs               gzip 压缩，只读底包
      manifest.json                型号、大小、镜像及关键文件/模块摘要
      boot                         从已校验清单生成的启动参数，不作为 shell 执行
    data/d-<随机代号>/upper         插件、配置、修改及 whiteout
    data/d-<随机代号>/work          OverlayFS 工作目录
    device/vendor/                 从本机旧系统提取的原厂固件命名空间
```

initramfs 先核对型号、完整镜像摘要、内核版本及精确内核摘要，再挂只读 SquashFS，
最后将 upper/work 合并为 `/`。`/rom` 可查看未修改底包，`/overlay` 为当前数据层。
原厂固件命名空间在合并后只读挂载，重置不清理它；原厂 NV 继续位于原来的分区。

目录没有 state 时继续原有启动；已有 state 损坏则进入原生恢复路径，不猜选另一份
系统。旧版回退由记录中的确切版本和数据代号决定。

## 构建及首次迁移

仍使用既有 workspace 和官方构建入口，F50 Pro `sources/finish/package` 将生成
包含 root-v1 启动适配和运行时的过渡固件；U30 Pro 不启用此功能。过渡固件本身仍
兼容可写 `/openwrt`，不在升级过程中强制切换布局。

在当前根 finalize 后，使用：

```sh
python3 tools/build-release.py run --workspace /原工作区 --profiles f50pro-6.12 \
  --label f50pro-system-image -- python3 tools/f50pro-system-image.py
```

构建主机需要 `squashfs-tools`；内核必须内置 SquashFS、gzip 解压和 OverlayFS。
产物放在 `release/f50pro-system-<版本>/`，发布前进行真实只读试挂载。目录还包含
规范 transition-boot.img，**它不是可以直接 dd 到设备的镜像**；必须由现有安装器
从本机模板生成 boot/vendor_boot/init_boot，再经独立批准部署。普通迁移应使用
同次生成的完整过渡固件，通过原安装器的保留数据升级流程装入新启动适配。

首次迁移分两步：先安装并验证过渡固件；再上传 system.squashfs 和 manifest.json，
执行以下命令。旧启动适配没有 `/run/mu300/f50pro-root-abi` 时命令明确拒绝修改。

```sh
f50pro-system verify /上传目录
f50pro-system stage /上传目录
f50pro-system activate s-<镜像完整SHA256> --confirm
reboot
```

首次激活默认使用新空白数据层，得到构建时初始设置；可用 `--keep-config` 明确迁移
白名单配置（UCI、SSH 主机密钥、账号、热点及 unisoc-modem 配置）。不复制旧插件
二进制、整个 upper、root 家目录或任意挂载目录，避免把已删除组件的程序搬回新版。
插件按需重装；含符号链接的迁移目录拒绝执行，保留原选择不切换。

## 校验、确认和回退

stage 先检查清单和镜像，再复制到同一容器的临时目录、复核并真实只读试挂载，
最后发布不可变版本目录。空间不足、校验失败或试挂载失败都不改变当前选择。
activate 再次试挂载，创建独立数据层，原子记录新旧版本和数据代号，不自动重启。

新系统启动后，由服务等待 40 秒，检查本机 ubus、LAN 地址及 SSH/HTTP 管理端口，
才确认启动成功；不以公网可达作为确认条件。未确认的版本最多尝试两次，后续启动
回到旧版本和旧数据层；镜像无法挂载时可在同次启动直接回退。已有 Android 启动
回退仍保留。用户空间故障不强行自动重启；可正常重启以触发下一次尝试。

```sh
f50pro-system status
f50pro-system rollback --confirm
reboot
```

底包和旧数据不会自动垃圾回收，空间不足时明确拒绝更新。首次迁移回退目标为旧的
可写 `/openwrt`，之后是前一版底包及其独立数据层。

**此版本只更新同一个精确内核的用户空间。** 新旧系统共用 Linux 启动槽，不能把
旧模块配给另一版内核，因此内核摘要不同会拒绝升级。跨内核整套回退必须另行实现，
不能绕过检查。原目录交换更新、传统 sysupgrade 及文件补丁 OTA 在此布局下阻断，
防止破坏状态或覆盖底包。

## 恢复出厂

```sh
f50pro-system reset --confirm
reboot
# 标准入口：firstboot -y，或 firstboot -y -r
```

命令仅保存请求。下次启动在任何 overlay 挂载之前清理所有受管数据层，重建当前
版本的空 upper/work；底包、设备固件、Android 分区和 NV 不动。同步的重置日志
支持在目录改名或状态提交中途断电后继续完成。旧版 overlay 也清理，重置后不恢复
旧插件/密码；只读底包版本仍保留。首次迁移保留的旧 `/openwrt` 是独立恢复备份，
不属于 overlay，也不在此操作里销毁。

因此会失去插件、自定义配置、SSH 主机密钥和本机保存在数据层中的其他修改，回到
底包的初始热点/管理配置。大文件若自行存到容器的数据层之外，不属于恢复出厂范围。

## 成套组件清理

`tools/product-payload.py` 的 COMPONENTS 声明文件、服务、菜单、RPC 和引用边界。
组装和刷新 staging 后都核对文件缺席、启动项、菜单、ACL 及剩余脚本引用；失败即
停止构建，结果写入 `/usr/share/f50pro/component-audit.json`。

不把内核中的电池/供电驱动混为 UI 删除，也不按单词扫描二进制。共享的
`mu300-charge` unsupported-device RPC 兼容约定明确记入报告：查询接口保留，充电
后台、页面及启动项已移除。新增组件也应声明自身边界，不能声称检查了所有可能的
运行时动态依赖。

## 离线验收

`test_f50pro_system.py` 验证损坏清单、路径逃逸、原子状态和失败试挂载。
`test_f50pro_mounts.py` 在独立 Linux 挂载命名空间中使用合成 ext4/SquashFS，真实
验证底包写入报只读、插件/配置写入 upper、恢复出厂、原厂固件只读保护、损坏新版
回退、两次未确认启动回退及重置改名中断恢复。不访问设备、NV 或真实启动分区。
