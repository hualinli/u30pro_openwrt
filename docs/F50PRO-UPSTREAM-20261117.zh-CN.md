# F50 Pro 上游整合验证（2026-11-17）

本轮范围、来源和后续队列见
[F50PRO-UPSTREAM-INTEGRATION.zh-CN.md](F50PRO-UPSTREAM-INTEGRATION.zh-CN.md)。
生产分支仅 `f50pro-slim` / `f50pro-6.12`，原始/兼容仓库工作文件未修改。

## 构建

沿用 `/home/lihualin/openwrt-build` 的现有 Linux 源、对象和唯一准备根。
使用受锁的 `tools/build-release.py run`，未新建源码/对象/根缓存。
Linux 构建副本安装器从干净的旧提交检出到父仓库已经固定的 `57e159c`，
只下载锁内缺少的三平台公开产物，逐项校验；父仓库 gitlink 没有进一步更新，
没有重新编译未变的安装器或 lpac。

新内核及完整模块编译通过，版本仍为 `6.12.94-u30pro-p1`：

- Image SHA-256：`b8dcbbe162f999cc6f1cf071ccbfdf65883c4718993f68fe81bf186f2e138d9f`。
- 配置 SHA-256：`711fdacce48d0dc4bc906a91be4fff1fee4b8e6fa150f677a46eaa48e0daba37`。
- NFQUEUE 三项配置在解析后的 `.config` 中均为 `y`。其值此前已由 router
  fragment 启用，不能仅凭 minimal fragment 新增文本断言最终配置发生改变。
- 来源收据包含当前 SIPA 两个源文件，不能沿用旧 Image 冒充这次修复。

内核日志：`out/build-logs/20261116-224130-f50pro-sipa-kernel-complete-11092/`。
路径日期使用 UTC；本次工作在本地时区为 11 月 17 日。

## 离线回归

- SIPA 实际生产 worker 函数以宿主等待队列执行，覆盖收/发线程的空闲停止、
  工作后停止、信号打断和停止后不继续工作；另核对 devm 释放/错误路径及首次
  resume 才唤醒的契约。新测试 2 项，接入常规 native 检查。
- 原 SIPA 缓冲所有权和流控回归同时保留；未以 host mock 宣称验证 DMA/MMIO。
- 真实 Linux 独立挂载命名空间：原 SquashFS/overlay/config-preserve/reset/
  损坏候选回退测试，以及执行三条启动入口的实际 `/run` 挂载命令，核对 0755、
  nosuid、nodev。仅使用临时合成根，不使用设备分区。
- 目标 OpenWrt ucode 正则 17 项，包括旧字面规则转换、64 个旧号码、元字符、
  新规则优先、无效配置拒绝、Unicode/多行及命令注入字面数据。
- 真实 jshn/shell 夹具覆盖旧配置保存、预览状态、分卡隔离、无效保存不写盘、
  被拦截消息不补发、重复事件、来电不受短信过滤影响；原完整转发 profile /
  secret / HTTP / SMTP / 初始化 barrier 夹具通过，传输均为 stub。
- 浏览器使用真实 common/forward 页面和对话框，后台为模拟；验证分卡保存、
  草稿、过滤器、历史、中英土语言及手机/桌面，包含 F50 无电源通知说明。
- 校时顺序：在盒装 Alpine busybox 环境执行 `tests/test_ntp_start.py` 的 5 项
  启动用例（真实 `busybox timeout`、stub `ntpd`），数字端点优先、失败回退原
  DNS 列表、自定义/DHCP 列表不探测、超时和收到 TERM 时停止探测，全部通过。
  stock `sysntpd` 的 staging 用例需要目标 OpenWrt 镜像，日常 macOS 运行会跳过；
  另行导入 `openwrt-25.12.5-armsr-armv8-rootfs.tar.gz`（SHA-256 与
  `tools/u30pro-package.py` 的 `BASE_SHA` 一致）执行该用例通过，确认锚点、
  jail 挂载、重复 staging 幂等和配置不变。
- 启动重试额度：`tests/test_update_layouts.py` 新用例覆盖两种物理槽位、非目标
  字节不变、成功位清零、CRC 重算、默认 6 次、显式 1–6 次及拒绝 `attempts 7`。
  宿主 BSD `wc` 会填充输出空格，macOS 也没有 `flock`；测试夹具提供裁剪空格的
  `wc` 和 `flock`/`sync` stub，既有 trial 用例因此改为在同一 fixture 环境执行。
  这些是测试宿主差异，目标 busybox `wc` 不填充且 OpenWrt 提供 flock。该文件
  7 项在 macOS 和盒装 Alpine busybox（另装 bash）环境均通过。
- macOS 针对翻译、产品清理、原流量功能、转发和 F50 硬件适配运行 34 项，
  33 项通过、1 项因目标镜像未在 macOS 进程启用而跳过；对应真实 OpenWrt
  转发集成另在 Linux 容器执行，不能把 skip 算作通过。

完整准备根核对新 Image、248 个配套模块、103 个来源输入、翻译、产品移除清单和已安装正则
helper，再执行既有调制解调器/eUICC/网络/LED 检查。最终日志：
`out/build-logs/20261116-224900-f50pro-integration-final-53746/`。

上述准备根核对记录的是 11 月 16 日那次构建；本次在
`tools/test-u30pro-root.py` 新登记 `opt/mu300/bin/mu300-ntpd`，来源输入计数会
变为 104。下一次在 Linux 工作区执行 sources → finish → 准备根核对时必须重跑，
不能把旧根的结果当作本提交已验证。

最终已安装短信夹具还通过关闭外部网络的容器复核：
`out/build-logs/20261116-225246-f50pro-regex-network-isolated-82953/`。

本轮试移植的流量 CSV（上游 `c83f30ab`）已按用户要求撤回；组件清理回归验证旧文件被删，
遗留页面、RPC 和 ACL 引用会使审计失败。普通流量统计、套餐和清空功能未变。

## 限制

这不是整个仓库 CI 全绿的声明；既有测试问题仍见 `F50PRO-CI-STATUS.zh-CN.md`。
没有生成发布 ZIP，没有刷写、重启、改配置或操作真实卡、NV/IMEI；
新内核上机启动、真实来电/短信、USB 外设和长时间联网仍需独立实机验收。
`release_ready` 保持 false。
