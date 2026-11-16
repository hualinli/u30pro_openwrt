# F50 Pro 首批未使用源码清理

日期：2026-11-17。起点为 `6bd5c31e`，构建目标仍唯一为 `f50pro-6.12`。
本批只删除已核对不在 F50 Pro 生产链路中的独立旧构建器和诊断工具。

## 删除范围

共 9 个跟踪文件，原始文本 366 行、16,348 字节：

- `arch/build-rootfs.sh`：MU300 / Linux 5.4 的 Arch Linux ARM 构建器，
  使用 pacman、systemd 和原 MU300 vendor overlay。
- `tools/mu300-peek/{Kbuild,build.sh,mu300_peek.c}`：面向旧 5.4 内核及
  UMS9620 地址的物理内存/MMIO 调试模块及其独立构建入口。
- `upstream/debug/{install-probe.py,mu300-probe.c}`：将复位探针插入旧
  MU300 主线内核启动阶段的源码/安装脚本。
- `upstream/stub/{build-stub.sh,entry.S,pmic-reset.c}`：用于旧 UMS9620
  引导研究的裸机 PMIC 复位程序。

不删除个人备份、下载、对象缓存、镜像或已有产物。对应旧生成物的忽略规则
保留，避免把历史缓存重新暴露成待提交文件。源码本身仍可从 Git 历史恢复。

## 依赖边界

本批检查了当前构建入口及其依赖：

- `tools/build-release.py` → `u30pro-build-all.py`，仅接受 F50 Pro profile。
- `u30pro-build.py` 使用 `platforms/ums9632/native/kernel/ums9632/` 的
  builder、overlay 和配置，而不是本次删除的 UMS9620 诊断程序。
- `u30pro-compiler.py` 和 `u30pro-runtime.py` 的静态工具/硬件服务源清单
  不包含被删除文件。
- `u30pro-package.py` 复制共享软件、F50 overlay、当前平台输入和固定
  安装器；没有调用 Arch 构建器或打包这组调试工具。

旧 `upstream/build.sh` 是唯一对已删除复位探针的外部可执行引用：移除调用，
并在最前面拒绝非空 `MU300_PROBE_STAGE`，使旧命令在下载或修改内核树前
明确失败。普通参考构建的补丁复用逻辑保留，并由既有重叠补丁测试验证。

`upstream/README.md` 标明 UMS9620 历史参考范围，移除已删除诊断程序的
使用说明。`docs/DISTROS.md` 标明历史范围，撤下 Arch 构建入口和旧安装步骤，
指向当前 F50 Pro 构建文档。

## 验证

- 42 项针对构建入口、补丁复用、公开输入、准备根复用及来源导入的单元测试
  全部通过，无跳过。
- 新增的旧诊断选项回归以不存在的 PATH 和空工作目录调用原脚本，验证不同
  非空参数都在任何外部命令/文件操作之前返回明确错误。
- `bash -n upstream/build.sh`、`git diff --check` 通过。
- `tools/u30pro-build.py check --sources-only` 通过，457 个原生来源输入匹配。
- 引用搜索确认没有继续调用被删除文件的构建/运行代码。

没有修改 F50 Pro 生产 overlay、原生内核/服务源、安装器子模块或平台摘要；
没有重编未变化的内核、刷新准备根、生成固件包或操作设备。
这不是全仓库 CI 全绿的声明，既有问题仍见 `F50PRO-CI-STATUS.zh-CN.md`。

## 留待后续

`upstream/` 其余源码、旧 MU300 构建器退出语句后保留的实现、旧发行版
组装路径及依赖它们的历史测试仍未一并删除。需要按后续批次继续核对，
本批不以名字里含 mu300/u30pro 作为删除共用代码的理由。
