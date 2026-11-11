# F50 Pro 测试状态（2026-11-11）

本轮复核清单涉及的 61 项测试，在 Linux 全部通过；macOS 通过，按条件跳过
1 项 Linux 专用 C 测试。覆盖公共输入收据、Docker shell 参数、block-probe、
uhttpd 密钥清理、保留配置／健康检查、备份恢复、iwinfo 别名及退役构建入口。

已修正 lpac 假产物版本、提取 Docker 命令的 SML_CHECK／LPAC_APKS 注入、
apk_retry 断言及密钥清理脚本执行权限。密钥测试用 Python 标准库提供真实摘要，
不依赖 macOS 缺失的 sha256sum。iwinfo 的单次 BSSID 别名解析修复编为 r102，
保持原 libiwinfo ABI，并同步源码指纹、准备根收据和文档。

这不代表整个 tests/ 套件已通过。广泛发现运行还暴露出清单外的旧问题，例如：

- test_build_release.py 仍要求 build-release.py 提供已移除的 installer_artifact、
  layout 等旧构建接口及 MU300 profile；其中 installer_artifact 的 AttributeError
  已单独复现。两个文件在本轮修改前后都没有变化。
- macOS 会执行依赖 Linux /proc/uptime 的 FIFO 客户端测试；现有 posix 条件
  不能排除 macOS。Android loop 测试另有 wc 输出空白的跨平台夹具问题。
- 广泛运行还出现其他旧测试／环境失败，未在本轮逐项完成归因。

发现这些额外失败后停止了全套运行，没有将它报告为全套通过。本轮只修复本次
审查清单，并单独验证其涉及的模块和正式准备根；完整 CI 的后续工作是整理
历史测试与当前 F50 专属架构的对应关系。

正式 sources／finish 及完整准备根检查通过，包含真实配置归档的标准输入恢复、
实际 ARM64 eUICC 测试、248 个内核模块匹配和共享服务回归。未刷写或重启设备。
