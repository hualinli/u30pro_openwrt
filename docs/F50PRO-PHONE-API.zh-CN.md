# F50 Pro 通话接口

原生 App 可以复用现有 LuCI 电话的两条链路：通过 HTTPS JSON-RPC 登录并控制通话，
通过 WebRTC 收发音频。在同一局域网中可先用 `https://192.168.126.1` 接入，客户端需
信任入口证书。设备配置了 Tailscale Serve 时，可用完整的 `*.ts.net` 域名访问控制接口。

## 登录和请求格式

向设备的 `/ubus` 发送 `POST`，`Content-Type: application/json`。调用 `session.login`
获取 LuCI 会话，使用设备现有的账号和密码：

```json
{"jsonrpc":"2.0","id":1,"method":"call","params":["00000000000000000000000000000000","session","login",{"username":"<username>","password":"<password>"}]}
```

成功响应的 `result[1].ubus_rpc_session` 是后续请求使用的登录令牌。账号需要
`f50pro-phone` 权限组，读权限包含 `state`、`history`，写权限包含 `connect`、`action`。
以下是读取状态的请求示例：

```json
{"jsonrpc":"2.0","id":2,"method":"call","params":["<ubus_rpc_session>","f50pro-phone","state",{}]}
```

请求成功时 `result[0]` 为 `0`，业务返回值在 `result[1]`。客户端还需处理顶层
`error`、非零 ubus 状态和 `result[1].error`。`connect` 返回的 `session` 是绑定到
当前 LuCI 登录会话的音频会话 ID，后续传在业务参数里。

## `f50pro-phone` 方法

| 方法 | 业务参数 | 返回值和用途 |
| --- | --- | --- |
| `state` | `{}` 或 `{"session":"<音频会话>"}` | `sims`、`sources`、`history_revision`、`connected`。带有效音频会话时还返回 `pending`、`action_error`、`call`、`audio` 和 `audio_failed`。 |
| `history` | `{}` | `records` 含最近最多 100 条记录，字段为 `number`、`source`、`kind`（`incoming`、`outgoing`、`missed`）、`started`、`ended`、`answered`、`seconds`。读写记录异常时另有 `warning`。 |
| `connect` | `{"offer":{"type":"offer","sdp":"..."}}` | 返回 `session` 和 `answer`（`type`、`sdp`）。设备同时只接受一个音频会话。 |
| `action` | `{"session":"<音频会话>","action":"dial","source":4,"number":"13800138000"}` | 发起外拨。号码按字符串传递，中国大陆 11 位手机号自动加 `+86`。 |
| `action` | `{"session":"<音频会话>","action":"answer","source":4,"key":"<当前来电 key>"}` | 接听当前处于 `ringing-in` 的来电。`source` 和 `key` 都取自该来电记录。 |
| `action` | `{"session":"<音频会话>","action":"hangup"}` | 挂断当前音频会话所控制的通话。 |
| `action` | `{"session":"<音频会话>","action":"disconnect"}` | 释放 WebRTC 会话，同时尝试结束该会话所控制的通话。 |

`sims` 和 `sources` 各有两个元素，按基带逻辑索引对应。`sims[i]` 为 `null` 表示该路
状态暂不可用，为 `[]` 表示已确认无通话。每条通话包含 `key`、`card`（逻辑索引）、
`source`（物理卡源）、`state`、`direction`、`number`。界面用 `source` 显示卡位和
选择外拨 SIM。F50 Pro 的 `4` 是外置 SIM 1，`3` 是外置 SIM 2，`0` 至 `2` 是内置
SIM 1 至 3。以 `state` 返回的可用卡源为准。

拨号、接听和挂断返回 `{"accepted":true}` 时，操作已排队。继续轮询 `state`，等
`pending` 清除，再按 `action_error`、`call` 和 `audio` 更新界面。没有客户端连接时，
设备仍会记录已观察到的来电和未接来电。

## 建立音频和接打电话

1. 创建 WebRTC PeerConnection，加入麦克风轨道。创建 SDP offer，等 ICE 收集完成后
   调用 `connect`，再将返回的 `answer` 设置为远端 SDP。当前接口一次交换完整 SDP，
   音频为单声道 G.711 μ-law（`PCMU/8000`），媒体通过 DTLS-SRTP 加密。
2. 带音频 `session` 轮询 `state`。现有网页每 800 毫秒查询一次，等待 `connected: true`
   后发起拨号或接听。超过 30 秒没有有效的状态查询或操作，服务会回收会话。
3. 等待 `call.state` 进入 `active` 并观察 `audio`。空闲时可用 `state` 轮询来电，
   `history_revision` 变化时刷新 `history`。原生 App 需自行管理麦克风权限和听筒路由。
4. 网页和 App 共用一个音频会话。结束使用时调用 `disconnect`，关闭 PeerConnection
   并释放麦克风。

当前固件仅提供 `br-lan` IPv4 的 ICE 候选，媒体目标为设备的 LAN IP、UDP `8444`，
当前实现只交换直连候选。Tailscale Serve 的 HTTPS 只承载信令。通过虚拟网访问时，
客户端还需要一条能到达该 LAN 地址和媒体端口的路径。首次联调可直接使用 F50 Pro 的
Wi-Fi 或 USB 网络，分别验证拨出、接听和双向声音。后台来电目前由客户端轮询发现。

实现入口见 [LuCI 客户端](../devices/f50pro/web-phone/overlay/www/luci-static/resources/view/f50pro/phone.js)、
[RPC 权限](../devices/f50pro/web-phone/overlay/usr/share/rpcd/acl.d/f50pro-phone.json)和
[WebRTC 服务](../devices/f50pro/web-phone/main.go)。
