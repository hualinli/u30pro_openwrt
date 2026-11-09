# Agent：F50 Pro 构建入口

本分支只构建 F50 Pro / MU3356；默认目标为 `f50pro-6.12`。
先读 BUILD.zh-CN.md、LOCAL-BUILD.zh-CN.md 和 F50PRO-SLIM.zh-CN.md。
硬件源与回执在 `platforms/ums9632/`，产品服务在 `devices/f50pro/`。

沿用原有 workspace、Linux 源/对象和受锁定的单个根 staging，不能复制另一套缓存。
工具文件名、平台 ABI、安装器接口和缓存仍使用部分 u30pro 名称。
所有编译、组包和目标测试使用 tools/build-release.py；新增修改必须收录进正式
组装路径，并通过来源回执、准备根和相关回归检查。修改内核必须重编匹配 Image/模块。
不把旧设备或 work 中的临时文件作为生产输入。

实际安装读取本机三镜像模板及动态槽位；不得写 NV/IMEI 或继承其他设备分区几何。
新源码的离线检查不能代替新镜像的上机启动验收。参考仓库与共享安装器子模块保持原状。
