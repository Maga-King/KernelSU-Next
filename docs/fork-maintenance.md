# 同步上游与维护分支改动

本分支面向一加 8e 的 OriginOS 移植。上游是
`https://github.com/KernelSU-Next/KernelSU-Next.git` 的 `dev` 分支。
同步使用普通 merge，保留双方历史；推送目标是 `Maga-King/KernelSU-Next`。

## 分支改动的位置

| 功能 | 独立实现 | 上游文件中的必要接入 |
| --- | --- | --- |
| 固定 SELinux 查询参考 | `kernel/feature/static_reference.{c,h,mk}`、`reference.policy`、生成脚本 | `Kbuild` 的一行 include、`Kconfig` 的选项、`selinux/rules.c` 的 include 和一次调用 |
| SELinux 查询隔离 | `kernel/feature/selinux_hide.c`、`scripts/tests/test_query_only.py` | 参考策略仅用于查询；真实权限检查、进程转换和系统 zygote 预检沿用活动策略；保留 app zygote 探测和活动 app 上下文校验 |
| Aster UI | `ui/home/`、`ui/shell/`、主题、动画及组件；详见 `ASTER_UI.md` | 保留全景/标准布局、壁纸与已有设置、刷新行为；上游安装/模块后端变更接入现有 UI，不恢复旧启动动画 |
| 分支 Manager 证书 | `kernel/manager/fork_manager_certificate.h`、`manager/signing-certificate.json`、签名准备与校验脚本 | `manager/apk_sign.c` 的 include 和两次证书检查；两个 Manager workflow 的签名准备与校验步骤 |
| 风险扫描默认关闭 | `userspace/ksud/src/risk.rs` 中缺失/不可读配置返回 false | 使用上游配置键 `risk.enabled`；显式开关仍由上游处理 |
| 分支说明 | 本文、`fork-manager-signing.md`、各功能 README | `docs/README.md` 的分支标题 |

上游已经包含 ZIP 风险扫描增强和 services 阶段防重复执行逻辑，直接沿用其实现。
不要再次在这些路径上叠加旧补丁。

保留上游 C/H 文件原有格式，只格式化三个分支自有 C/H 文件。
`scripts/check_fork_format.py` 是该范围的清单，CI 使用 clang-format 18.1.8。
不要对整个 `kernel/` 执行格式化后提交，否则会重新产生大量无关差异。
新增分支自有 C/H 文件时，把它们加入这个清单。

签名密码和私钥继续使用现有 `FORK_MANAGER_*` Actions secrets。
不要通过复制整份上游 workflow 或改写其构建任务来添加分支逻辑；签名细节维护在独立 Python 脚本中。

## 后续同步

在干净的工作区执行：

```sh
git switch dev
git pull --ff-only origin dev
git fetch upstream dev
git merge --no-commit --no-ff upstream/dev
python3 -m unittest discover -s scripts/tests -v
python3 scripts/check_fork_format.py
git diff --cached upstream/dev -- kernel/manager/apk_sign.c kernel/selinux/rules.c userspace/ksud/src/risk.rs
git commit
git push origin dev
```

首次使用该克隆时添加 `upstream` remote；格式检查需要安装
`python3 -m pip install clang-format==18.1.8`。测试运行环境需要 C 编译器和 Rust 编译器。
合并出现冲突时，先理解上游接口变化，再保留表中列出的行为。
不能用全局 `ours`/`theirs` 策略掩盖冲突。

SELinux 开关开启和关闭的内核编译由 `static-reference-test.yml` 验证。
Manager 完整构建继续使用现有 workflow。
这种布局减少冲突范围；上游修改同一接口时仍可能需要适配。

## 2026-10-29 同步

从分支 `059a87a5` 合并上游 `b427a3f9`，纳入 8 个提交：Linux 6.19
preinit 接口适配、mount namespace 系统调用适配、bind mount 下的 `init.rc`
识别，以及 SUSFS 控制节点的授权和标签修复。

管理器随上游移除安装页的内核模块屏蔽选项和对应参数传递；开发者仍可使用
ksud 的 `--block-module`。Aster 主界面、全景/标准布局、壁纸、主题、刷新和
分支更新源均保留。`Flash.kt` 的资源读取适配与上游参数变化同时保留。

本次合并不改写三套参考策略、查询隔离修复、Manager 签名配置或风险扫描默认值。
按仓库主人本次要求，验收重点为关闭静态参考策略和开启 ColorOS17 参考策略。
两种配置的 Android 15 / 6.6 内核均已通过 Actions 实际编译：
https://github.com/Maga-King/KernelSU-Next/actions/runs/40817261327
这里的关闭仅指静态查询参考功能，不是关闭系统 SELinux enforcing。

23 项回归测试（含 C/Rust 运行测试）和分支 clang-format 18.1.8 检查通过。
arm64 Aster `assemblePreview` 成功。上游遗漏删除的 22 种语言、110 条
`install_block_modules*` 文案导致 lint ExtraTranslation 错误，已随同步清理；
清理后 `lintPreview` 通过，零错误。其余翻译与 Aster 资源保留。
完整多架构构建按主人要求取消；未进行真机刷入验证。

## 2026-11-18 同步

从分支 `18d0f0fa` 合并上游 `aa235b99`。保留 Aster、分支签名、风险扫描默认值
和静态查询参考。上游的策略 generation、AVC 刷新、内核 ABI、Manager 安装和
ksud 修复一起合入。

`selinux_hide.c` 保留查询与实际授权的边界。查询上下文只在独立参考策略中解析；
安全状态页使用配对的发布和读取操作，回调可能仍在使用的参考策略不会提前释放。
上游 `setprocattr` 和 `inode_setxattr` hook 依赖与活动策略关联的备份，
因此此分支继续把进程转换和文件标签授权交给原生 SELinux。

## 2026-11-26 同步

从分支 `81f5a3ba` 合并上游 `3660779e`（93 个提交）。合入 `logd` 对 `su` 域进程属性
的读取授权（仅作用于活动策略，不影响静态或动态查询参考）、`ksud` 在
`disable_module` 与 `clear_config` 中的 `module_id` 格式校验，以及 SUSFS LKM
分层重构、PAC 安全内联桩、集中式 hook 能力映射和 BTF `lsm_hook` 修复。

Aster UI、分支 Manager 签名固定、风险扫描默认关闭、三套静态 SELinux 查询参考与
查询隔离边界保持不变。

## 2026-11-29 同步

从 `e70e6439` 合并上游 `448405a1`，共同基点 `3660779e`，上游新增 83 个提交。
策略修改入口采用上游的 `LOAD_POLICY` 检查：由调用者在活动 SELinux 策略下的权限决定。
`ksud` 的延迟加载和启动资源解压修复一起合入。

审查切域时要同时看 KSU 和独立的 SUSFS 模块。这次上游除了修改主模块，还在 SUSFS 的
构建和初始化表中注册了另一套进程切域和文件改标签处理器。此分支未编入这套处理器、
强制写 SID 的辅助代码或找不到目标时替换首个 LSM 回调的逻辑。通用路径访问检查仍可
拒绝访问；SELinux 自身对进程域和文件标签的授权决定继续由设备内核执行。
`c0090aa6`、`13e84794`、`059a87a5` 的切域隔离仍适用于动态和静态参考。

独立 SUSFS 保留本分支原有的 v2.3.0 命令和运行行为。上游新挂载代码有一条相对路径回退会
忽略调用方传入的目录文件描述符；包变化观察器在卸载期间也可能重新排队。因此本次没有采用
v2.4.0 的新挂载视图、优先级 UID 过滤、统计结果扩展或全局 boot cmdline 改写。
模块内修正了诊断层编号的注释。

动态参考的含义、旧应用兼容范围和检测报告的证据见
[SELinux 兼容性审查](selinux-compatibility.md)。

Manager 对内核已经接受的请求才保存；需要下次启动才能生效时保留请求并提示重启，
硬错误和保存失败分别提示。启用要求三个查询入口均已就绪；任一入口被占用或注册失败时，
撤回本模块的查询视图，并且不覆盖第三方的处理器。只有缺少备份导致的延迟请求会向 Manager
返回 `-EAGAIN`。仅看到开关选中或安装了动态版 APK，不能判断本次启动的实际状态。

小米 madrid 的原始 CIL 未通过严格断言检查（1,507 个源码位置）。清洗删除了这 1,507 条断言，再按
既有配方去掉全部 permissive 标记和两个系统域的 `execmem`，其余授权不动；重新编译通过并替换了
HyperOS 静态文件。类型覆盖、permissive 域、execmem 与 ABI 的前后对比见
[清洗与来源记录](../kernel/feature/references/hyperos-madrid-20261129-wash.json)。

25 项主机回归均通过（含 C/UBSan、Rust 和 9 种开关/故障场景）。Android 15 / 6.6 ARM64
DDK 编译通过动态、OriginOS、ColorOS17 及现有 HyperOS 四种配置；静态产物逐字节核对了
嵌入策略，动态产物未包含静态策略。独立 SUSFS 也已编译并核对符号，未发现替代 SELinux
切域或文件标签授权的处理器。

用户空间验证：Android arm64 的 `ksud` 通过 `cargo check --locked`；Manager 的
arm64 Preview Kotlin、KSP 和资源编译通过（本机 Gradle 9.8.0、JDK 21、Android SDK 37）。
这是编译检查，没有打包发布或真机刷入。

## 2026-12-08 同步

从 `4dd24ec4` 合并上游 `b810f4c6`（共同基点 `448405a1`，上游新增 30 个提交）。
上游在 `364392ff` 将实验性 SUSFS 2.4.0 改动迁出 `dev`（回到与本分支一致的 v2.3.x 基线），
本次顺带合入其后的 14 个 SUSFS 修复与优化（`sus_path` 无锁 RCU 双哈希索引与重注册替换、
`lsm_hook` 去除编译期 `sizeof(security_hook_heads)` 边界假设、`create_gate`/`create_vfs`
就绪与回退修复、out-of-tree `HooKern` 头文件路径修复及 `ANDROID_GKI_VFS_internal` 导入），
同时保留 `susfs_main.c` 的 19 层诊断索引注释与原生 LSM 边界说明。

KernelSU 主模块与 `ksud` 合入音量上键 3 次触发 `fastbootd` 救援（`KSU_IOCTL_CHECK_FASTBOOTD`）、
Android 17 / 6.18 的 `ANDROID_GKI_VFS_internal` 命名空间导入、延迟加载关闭 `ksud execve` hook、
`bootctl` 参数拆解修复、`prop-rs-android` 依赖升级与 UAPI 许可证说明更新。Aster UI、分支签名、
风险扫描默认关闭、三套静态 SELinux 查询参考（含 11-29 清洗后的 HyperOS madrid 策略）与查询隔离
边界全部保持不变。
