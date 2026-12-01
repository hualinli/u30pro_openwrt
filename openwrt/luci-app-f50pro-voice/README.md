# F50 Pro SIP 电话与语音信箱

SIP 客户端通过 UDP 注册到 Asterisk，使用 RTP 传送 G.711 μ-law（PCMU）音频。
Asterisk 使用本机 FastAGI 和 AudioSocket 连接蜂窝电话。
LuCI 的「蜂窝 → 电话设置」管理网关和来电设置，「蜂窝 → 语音信箱」播放和删除留言。

这是 F50 Pro 的独立实验插件。运行需要语音实验内核、已启动的原厂音频 DSP
和可双向录放的 ALSA 声卡。

## 准备实验环境

1. 使用同一套 OpenWrt 25.12 软件源安装实验插件和 Asterisk 依赖。音频内核
   模块必须匹配实验内核。
2. 网关按原厂顺序先启动 PCM 5 的采集和回放，再使用 PCM 9 以 8 kHz 采集、
   PCM 18 以 16 kHz 回放。此组合已用于电信 SIM 2 的原生 SIP 实机呼入和回拨。

首次在 LuCI 启用网关时，插件会在全新 Asterisk 上初始化局域网 UDP 分机和
FastAGI 密钥，并启动 Asterisk。自动生成的 SIP 分机密码保存在
`/etc/asterisk/f50pro-voice-pjsip.conf`。已有自定义 Asterisk 配置时，按下面的步骤接入。
3. 以 `/usr/share/f50pro-voice/asterisk/pjsip.conf.example` 为参考，配置
   Asterisk 分机 `f50-sip`、密码和本机 LAN 或 VPN 的监听地址。在 Asterisk
   的 `extensions.conf` 中加入
   `#include /usr/share/f50pro-voice/asterisk/extensions.conf`。
4. `/etc/config/f50pro_voice` 是插件的 UCI 配置文件。FastAGI 密钥单独放在
   `/etc/f50pro-voice/agi.key`（权限 `0600`）。首次配置时，在有 `openssl` 的
   OpenWrt 上运行以下命令。插件升级时继续使用已有密钥。

   ```sh
   (
     set -euC
     umask 077
     mkdir -p /etc/f50pro-voice
     key=/etc/f50pro-voice/agi.key
     if [ ! -e "$key" ]; then
       secret=$(openssl rand -hex 32)
       printf '%s\n' "$secret" > "$key"
     fi
   )
   ```

   将同一值设为 Asterisk `extensions.conf` 的 `[globals]` 中的 `F50_AGI_KEY`。
   包含密钥的 Asterisk 配置应仅供管理员及 Asterisk 帐号读取。
5. 启动 Asterisk。进入 LuCI「蜂窝 → 电话设置」，选好通话 SIM 并启用网关。
   使用配置的 SIP 地址和密码在客户端注册 `f50-sip`，端口为 UDP 5060。
   SIP 和 RTP 均须能从同一局域网或 VPN 到达设备。

应用设置时服务会重新加载。当前一次桥接一通电话。
FastAGI 和 AudioSocket 均监听本机回环地址。

## 语音信箱

语音信箱默认关闭。开启后，已注册分机优先响铃。无人接听、或者没有可用分机时，
响铃超时后设备才接起，响提示音后录制最多 60 秒。对方提前挂断时结束。
一个信箱最多保存 50 条，满时停止接收新留言。已完成的留言保存到
`/etc/f50pro-voice/mailbox/`，正常重启后仍可播放。干净重装会清空 OpenWrt 数据。

## 离线回归

```sh
python3 -B openwrt/tests/f50pro-voice.py
```

在安装 Asterisk 依赖及 Python 的临时 OpenWrt 容器中运行
`python3 -B openwrt/tests/f50pro-voice-asterisk.py`，使用模拟基带和 PCM 验证
原生 SIP 呼入、拨出、无人接听、录音和删除。

## 来源

- [Asterisk AudioSocket 协议](https://docs.asterisk.org/Configuration/Channel-Drivers/AudioSocket/)
