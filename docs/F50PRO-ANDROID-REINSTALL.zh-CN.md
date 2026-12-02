# 从源码生成 Android 重装 ZIP

已有 `mu300root` 分区的 F50 Pro（MU3356）可在运行原厂 Android 时，通过
F50 Pro 管理面板的「系统」页选中完整安装 ZIP。刷写由设备本机执行。每次只导入
一个完整 ZIP，沿用与电脑安装相同的只读系统和分区写入流程。

## 准备构建环境

在 Linux x86_64 或 WSL2 Ubuntu 中构建，建议使用 Ubuntu 24.04。Android 签名打包需要
Python 3.11 或更新版本及 OpenSSL 3。按[公开构建指南](BUILD.zh-CN.md#准备主机)安装依赖，
启动 Docker 并启用 ARM64 模拟。构建阶段无需连接设备。

在包含本指南的 F50 Pro 分支的仓库根目录初始化子模块。

```sh
git submodule update --init --recursive
```

## 准备 Ed25519 签名密钥

如果设备已经信任一个发布者公钥，继续用与之配对的私钥签发新版。首次签发才需要生成密钥对。
下面的命令将密钥放在 Git 工作区外，已有同名密钥时会停止。

```sh
key_dir="$HOME/.config/f50pro-reinstall"
install -d -m 700 "$key_dir"
(
  set -eu
  umask 077
  test ! -e "$key_dir/signing.pem"
  test ! -e "$key_dir/f50pro-reinstall.pub"
  set -C
  openssl genpkey -algorithm ED25519 > "$key_dir/signing.pem"
  openssl pkey -in "$key_dir/signing.pem" -pubout > "$key_dir/f50pro-reinstall.pub"
)
```

`signing.pem` 留在构建端并妥善备份。交给设备的是 `f50pro-reinstall.pub`。

## 构建签名整包

在仓库根目录运行。若沿用既有工作区或私钥，把下面的路径改成实际绝对路径。

```sh
key_dir="$HOME/.config/f50pro-reinstall"
build_workspace="$HOME/openwrt-build"
sudo env F50PRO_REINSTALL_SIGNING_KEY="$key_dir/signing.pem" \
  python3 tools/build-release.py build --profiles f50pro-6.12 \
  --workspace "$build_workspace" --jobs 4 --label f50pro-android-release
```

首次构建会准备公开依赖并编译，后续沿用同一个工作区。终端会给出构建日志路径，日志末尾的
`release` 字段是本次产物。`release/` 下会同时生成完整 `.zip` 和对应的 `.zip.sha256`。
签名构建会在同一个 ZIP 中加入 `android/reinstall.json`、`android/reinstall.sig` 和 Android
本机安装运行时。未设置签名变量时，生成的 ZIP 可用于电脑安装器，Android 面板会拒绝导入。

使用 GitHub Actions 时，在仓库的 Actions secret 中配置 `F50PRO_REINSTALL_SIGNING_KEY`，
值为私钥 PEM **内容**。手动运行 `F50 Pro public-source build`，从 `f50pro-openwrt` 构建产物下载其中的完整 ZIP。
本机构建的同名环境变量接收的是私钥**文件路径**。

## 校验 ZIP 和签名

把 `zip` 改为构建日志中给出的完整路径。以下校验分别检查整包 SHA-256 和 Ed25519 签名。

```sh
zip='/绝对路径/release/本次构建的完整安装包.zip'
key_dir="$HOME/.config/f50pro-reinstall"
(
  set -eu
  cd "$(dirname "$zip")"
  sha256sum -c "$(basename "$zip").sha256"

  verify_dir=$(mktemp -d)
  trap 'rm -rf "$verify_dir"' EXIT
  unzip -p "$zip" android/reinstall.json > "$verify_dir/reinstall.json"
  unzip -p "$zip" android/reinstall.sig > "$verify_dir/reinstall.sig"
  openssl pkeyutl -verify -rawin -pubin -inkey "$key_dir/f50pro-reinstall.pub" \
    -in "$verify_dir/reinstall.json" -sigfile "$verify_dir/reinstall.sig"
)
```

上传时使用完整 ZIP。Android 面板还会根据签名清单校验每个安装载荷的摘要。

## 在 Android 面板部署公钥

设备须为已 Root 的 F50 Pro（MU3356），已经安装带「OpenWrt 干净重装」功能的 F50 Pro
管理面板，并有至少 2 GiB 的 `mu300root` 分区。首次安装、创建分区或继续未完成的分区操作时，
使用[电脑安装器](../devices/f50pro/START-HERE.md)。

首次在设备上配置验签公钥，可通过已授权的 ADB 连接执行下面的命令。若面板已有公钥，
保留现有信任配置，并用配对的签名密钥构建新版。

```sh
key_dir="$HOME/.config/f50pro-reinstall"
adb push "$key_dir/f50pro-reinstall.pub" /data/local/tmp/f50pro-reinstall.pub
adb shell "su -c 'set -eu
  test -x /data/adb/ufi-relay/f50panel
  test ! -e /data/adb/ufi-relay/f50pro-reinstall.pub
  umask 077
  cp /data/local/tmp/f50pro-reinstall.pub /data/adb/ufi-relay/f50pro-reinstall.pub
  chmod 600 /data/adb/ufi-relay/f50pro-reinstall.pub
  rm /data/local/tmp/f50pro-reinstall.pub
  sh /data/adb/ufi-relay/panel-service.sh stop
  sh /data/adb/ufi-relay/panel-service.sh start'"
```

登录面板并修改初始管理密码。之后可从连接 F50 Pro 的手机浏览器上传同一公钥签发的新版，
刷写由设备本机完成。

## 每次重装

1. 切回原厂 Android，连接 F50 Pro 热点后打开管理面板。默认地址为 `http://192.168.0.1:2345/`。
2. 登录并打开「系统 → OpenWrt 干净重装」，上传带签名的完整 ZIP。
3. 核对版本，输入「清空 OpenWrt」并开始。写入回读通过后重启。
   重装清空原 OpenWrt 文件、配置和插件，保留 Android 数据和 NV。
4. 重新连接设备，打开 `http://192.168.126.1/` 确认 LuCI 可登录。需要核对构建版本时，
   通过 SSH 读取 `/etc/mu300/image-version`，与上传时面板显示的版本比较。

面板先校验签名和所有安装文件，再执行设备身份、现有分区和活动槽核对。
分区写入回读通过后才写入并核对另一槽的启动镜像；下次启动选择最后提交。
遇到故障时留在 Android 查看面板状态。失败的日志和启动备份在面板的
`reinstall/job-*/` 私有目录，成功后清理该次上传及暂存文件。

若面板提示暂存空间不足，请在 Android 中释放空间。安装成功后即可删除手机或电脑上的 ZIP 原件。
