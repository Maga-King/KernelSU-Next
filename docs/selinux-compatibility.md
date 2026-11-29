# SELinux 参考策略与应用兼容性（2026-11-29）

这里的“动态”是指 KSU 添加本轮规则之前，复制设备当时的活动策略作为查询参考。
如果 ROM 或更早运行的组件已经改过策略，这份副本也会包含当时的修改。
“静态”是安装包内选定的策略；策略版本、类和权限编号不匹配或解析失败时回退到动态副本。
两种方式都不能证明设备处于出厂状态。静态校验检查的是接口编号，没有比较 ROM 指纹、
进程域、授权规则或 MLS 约束；文件能被内核解析，不代表它适合这个 ROM。

历史提交 `3aa57ac3` 改的是静态 OriginOS 文件，恢复了当时清理时误删的正常权限。
真正修复应用启动的是后续 `c0090aa6`、`13e84794` 和 `059a87a5` 对预检和实际切域的处理。
使用动态参考时，不会读取那份 OriginOS 文件。

## 哪一侧决定应用能不能切域

| 操作 | 由谁决定 |
| --- | --- |
| 系统 zygote 在降 UID 后、切换应用域前做预检 | 设备的原生 SELinux |
| 应用或 app zygote 校验活动策略里已识别的应用目标域 | 原生处理器完整检查用户、角色、类型和 MLS。只要类型存在就放行是错误的；原生拒绝也不能被参考覆盖。 |
| 实际切换进程域、SELinux 对文件重新标记的授权、修改活动策略的授权 | 活动策略；查询参考的 SID 不作为这些操作的凭据。 |
| 其余适用的上下文、访问矩阵及状态查询 | 可以得到参考视图。应用若先查询再决定是否继续，即便内核本可允许，也可能自行退出。 |

维护时优先保住前三项，不要给参考补一个域就当作修好了切域。验证 ROM 升级时，应选此前会出错
的应用，在同一 ROM 构建上比较普通启动及隔离服务启动；保留进程退出原因和相应的 SELinux
拒绝记录。主机测试覆盖了“域只存在于活动策略”以及无效角色和 MLS；不能代替目标设备验证。

本次把 Manager 中待保存的开关与内核本次已生效的状态分开。如果动态副本已经释放，
内核接受下次启动的请求，但本次查询仍走原生处理器，Manager 会提示重启。如果内核拒绝请求，
Manager 显示错误并保留原设置。主机测试还覆盖关闭、回滚和其他组件已接管回调的情形；
这些测试不验证运行中卸载模块的安全性。

## 这台澎湃的静态文件换成了什么

**已替换：`kernel/feature/references/hyperos.policy` 现由这台机器的分区 CIL 编译。**
采集设备为小米 `madrid / M154FF`，HyperOS 4 `OS4.0.31.0.XEOCNXM`、Android 17。
五个分区的 88 个静态文件（含 `/system/bin/init`）与设备侧 SHA-256 一致，另记录了 4 个
SELinux 状态值。采集的是分区源文件，未导出本次启动的活动策略二进制，也没有独立验证 OTA 签名。

| | 替换前的 HyperOS 参考 | 现在的参考 |
| --- | --- | --- |
| 来源 | `DNA_HYPER` 解包 | `madrid / OS4.0.31.0.XEOCNXM` 只读分区 |
| vendor 映射 | `202504` | `202404` |
| 具体类型数 | 4,458 | 5,841（比旧文件多 1,385 个该机器已有的类型） |
| 策略格式 | v30 | v30（固件 init 传 `-c 30`；内核报告的 33 是上限） |
| permissive 域 | 0 | 0（该固件实际有 50 个，按配方删除标记，见下） |
| 编译检查 | 当时未启用 `neverallow` 检查 | 启用断言检查，退出码 0，无失败位置 |

### 清洗做了什么，没做什么

未改动的十份 CIL 启用断言检查后，在 1,507 个源码位置报告
1,403 个 `neverallow` 和 104 个 `neverallowx` 失败。第一步只删除这 1,507 条断言语句：`allow`、
`allowxperm`、类型、属性、类、权限、角色、用户、布尔、`genfscon`、上下文、约束语句的数量与
顺序逐条核对未变（语句总数 121,749 → 120,242）。这些断言本身不进入二进制——固件 init 给 secilc
的正是 `-N`，设备跑的就是不加断言检查的那套授权。

第二步是 `kernel/feature/static-reference-README.txt` 里既定配方的查询视图部分：

- 删除全部 50 条 `(typepermissive …)`，这样从参考回答的查询不会带上 `AVD_FLAGS_PERMISSIVE`；
- 删除 `system_server`、`system_server_startup` 的 `process:execmem`，保留应用与 JIT 域（含
  `app_zygote`、`webview_zygote`、`zygote`）的同一权限。

这两步之外没有改动：成品与第一步结果相比，`allow` 组合零增删，除 `execmem` 外零权限变化；
访问向量表条目仍是 183,630，类仍是 108，类到权限映射与 6 个 policy capability 不变。该固件确实
把这 50 个域设为 permissive（含 `system_server`、`system_app`、`platform_app`、`priv_app`），
这份事实完整记在[清洗记录](../kernel/feature/references/hyperos-madrid-20261129-wash.json)的
`device_facts_not_in_this_file` 里。

第三步是权衡后**没有做**的：删掉违规授权让断言成立。那需要裁掉 19,314 条不同的 `allow` 语句、
涉及 48,524 处反例引用，会连 `init` 写属性这类平台级规则一起删掉；设备本来就不受这些断言约束，
删掉只会让参考与它描述的 ROM 不一致。因此保留授权、删除断言。

同一次构建对原样输入加 `-N` 得到的二进制可作为对照：类（108）、角色（4）、用户（1）、策略能力、
访问向量表条目数完全相同。差别是三处已说明的删除（11 个断言专用属性、50 个 permissive 标记、
2 个 `execmem` 权限），没有任何授权规则被增删。

### 为什么这个文件适合做查询参考

内核在启用静态参考前比较 ABI：`policyvers`、类数量、逐位类名、每个类的权限名与编号。新文件与
旧文件的这四项完全相同（108 个类，同样顺序，同样的类到权限映射，同样的 6 个 policy capability），
所以替换不会因为编号不同而回退动态备份。旧文件缺的那 1,385 个类型，正好是这台机器上真实存在的
厂商类型；查询它们时旧文件只能回答“没有这个类型”。

成品可回读：同一版 libsepol 读出再重写，大小仍为 3,094,720 字节、SHA-256 不同，但反编译出的
CIL 逐字节相同、元数据逐项相同。
[本次输入哈希、编译器、断言清单与清洗结果](../kernel/feature/references/hyperos-madrid-20261129-validation.json) ·
[逐条删除记录](../kernel/feature/references/hyperos-madrid-20261129-wash.json) ·
[现行文件的来源记录](../kernel/feature/references/hyperos-audit.json) ·
[被替换的旧记录](../kernel/feature/references/hyperos-dna-hyper-audit.json)。

### 这份文件与四个检测报告的关系

先分清两件事。**检测器读的是正在运行的活动策略**，不是这个文件；四份样本都跑在应用域里，而
应用域对 `selinuxfs` 没有任何权限（平台 neverallow），读不到 policy 二进制、permissive 表或
`/access`。所以换参考文件**不会**改变检测器从系统里读到的任何一项。这个文件能影响的只有一处：
模块或 root 侧通过 KSU 的查询入口问“某域能做某操作吗”时，答案来自这里。

下面的值都是从成品二进制反编译后查的，不是从 CIL 文本推的：

| 报告里可能看到的项 | 本文件的对应事实 | 参考能做/不能做的 |
| --- | --- | --- |
| Maple「SELinux状态来源被拒绝」 | `untrusted_app` 与各版本应用域对 `selinuxfs` 没有任何权限（平台 neverallow 如此）；`priv_app`、`platform_app`、`system_app` 可 `read/open/getattr`，`system_server`、`zygote`、`app_zygote` 另有写权限。旧文件同样如此，差别在旧文件没有这台机器的类型。 | 参考改不了应用能否读到 selinuxfs。 |
| Maple「网络链路边界特征」/「网络邻居边界特征」 | 应用域的 `netlink_route_socket` 权限随域不同：`untrusted_app` 无 `nlmsg_getneigh`，`untrusted_app_25/27/29/30/34` 有，`platform_app`、`system_app`、`radio`、`system_server` 还多 `nlmsg_readpriv`。这是该固件的取值，参考原样保留。 | 这两项由内核与活动策略决定；从参考删这些授权只会让模块的查询答错，检测器看不到差别。 |
| Maple「系统服务可执行内存授权」 | 参考里 `system_server`、`system_server_startup` 已无 `process:execmem`，应用与 `app_zygote` 等 JIT 域仍保留。设备实际策略里两者都有——那是 ROM 的授权，记录在清洗记录中。 | 只影响“问参考”时的答案；不改变 system_server 进程里已映射的可执行内存。 |
| Hunter「SELinux is closed」、Duck「强制执行模式」 | 属于运行状态，不由参考决定。此次采集的 `enforce` 为 1，但该固件把 50 个域设为 permissive（含 `system_server`、`priv_app`、`platform_app`、`system_app`、`radio`、`audioserver`、`cameraserver`），这些域的拒绝只审计不拦截。参考删掉了这些标记，设备侧没有变。 | 参考删标记只影响查询返回的 permissive 标志；enforcing 状态与逐域拦截仍然由设备决定。 |
| Maple「检测到Selinux修改（侧信道）」、Duck「策略偏差」 | 参考里没有任何 KSU、SUSFS、Magisk、APatch 命名的类型或属性，也没有 permissive 的 `su`；`su` 类型存在但不 permissive。 | 参考不是侧信道的来源；这项由模块与内核决定。 |

这段结论要一起看：**把 permissive 标记和系统服务 execmem 从参考里删掉，是让查询视图干净，不是
让设备上的拦截生效**。设备侧的那 50 个 permissive 域还在，`system_server` 仍有 execmem。要让
检测器看到的信号减少，只能改设备侧的东西：`selinux_hide`/SUSFS 的隐藏面、不要把自建类型塞进
`appdomain`、挂载与属性面的处理。参考文件做不了这件事。

## 怎样解读检测器的报告

用户确认截图使用**动态参考**，未记录当时的 ROM 和检测器版本。截图中的七条中文提示
全部与这份 **Maple 3.0.0** 样本的文案相符（仅有空格差异）。据此可以判断截图与 Maple
高度吻合，不能确认截图的准确版本、当次执行了哪些检查，或某条提示的原因。

以下结论来自本机 APK 的包信息、签名校验和可读资源，未安装或运行样本。SHA-256 为文件哈希前 12 位。

| APK | 包名、包内版本（版本号） | 签名校验 | 可从资源确认的报告类别 | SHA-256 |
| --- | --- | --- | --- | --- |
| Hunter | `com.zhenxi.hunter` 6.72（672） | v3 通过 | 设备信息、环境风险 | `95e30a8aeaa7` |
| Maple | `com.maple.detect` 3.0.0（77） | v2 通过 | 网络、模拟器、Root、应用环境；包含上述七条中文文案 | `cbb39df3563d` |
| 春秋 Native Check | `com.chunqiunativecheck` 4.6.4（77） | v2 通过 | 环境核验、密钥与证书、系统安全信息 | `79a5cdf59484` |
| Duck Detector | `com.eltavine.duckdetector` 2026.11.28-40404dc16fc5（1125） | v2 通过 | 内核、启动状态、SELinux、文件系统 | `eeaa57d4c133` |

Hunter 的文件名虽然写成 6.7.2，文件与[作者发布的 6.72 APK](https://github.com/w296488320/HunterUpdate/blob/eda6ba8e470d558ec34d6ffe7e0035662f7ddf37/Hunter_v6.72_672_2026-08-30_230447_release.apk)
逐字节相同。其余三个样本的签名校验只确认 APK 内部完整性。下文引用的 reveny Native Detector
是另一个项目，不等同于所给的春秋 APK。

四份样本对 SELinux 的表述并不相同：

| 样本 | 可从包内确认的 SELinux 文案 | 应如何解读 |
| --- | --- | --- |
| Hunter 6.72 | 有 `SELinux` 分组和 `SELinux is closed:`。 | 能确认有关闭状态的文案；没有证据说明本次设备处于该状态。 |
| Maple 3.0.0 | 分开显示“SELinux状态异常”“SELinux策略兼容异常”或“检测到Selinux修改（侧信道）”。另有“未发现SELinux策略异常”“SELinux状态来源被拒绝，结果未知”“SELinux策略检查不可用({0})”。 | “未知”或“不可用”不能算作检测到修改，也不能算作通过。截图匹配的是异常文案，原因未验证。 |
| 春秋 4.6.4 | 默认及中文展示字符串能确认“环境核验”，没有找到明确的执行模式或策略兼容性提示。 | 这份证据不足以确认或排除具体 SELinux 检查。 |
| Duck 1125 | 有“SELinux”“安全状态”“SELinux 策略”；在“强制执行模式”下可分别显示“可见策略状态整体一致”“仅发现轻微策略偏差”或“策略分析发现了明显偏差”。 | 执行模式和策略差异是两个判断；某项规则偏差不等于设备退出 enforcing。 |

下表将截图文字与 Maple 包内原文逐条对应。没有这次运行的原始数据，不能从结果页反推出软件的实现：

| Maple 包内原文 | 这项提示能说明什么 |
| --- | --- |
| 检测到KernelSU特征 | 工具把结果归在 KernelSU 类别。标题没有说明它确认了哪个组件，更不能用来确定 KSU 版本。 |
| 检测到Selinux修改（侧信道） | 工具把观察到的差异称为侧信道。截图没有计时数据，无法识别它与上游修复是否为同一现象。 |
| 网络链路边界特征 | 指向网络接口或链路的可见性；没有显示应用成功读出了接口数据。 |
| 网络邻居边界特征 | 指向网络邻居信息的可见性，与上一项是不同的报告项；没有显示应用取得了邻居表。 |
| 系统服务可执行内存授权 | 提示涉及系统服务的内存权限；返回的权限信息、已经分配可执行内存、已经在其中执行代码是三件不同的事。 |
| SELinux策略兼容异常 | 工具判断策略与其预期有差异。没有同构建原厂基线，无法从这条提示定位是哪份 ROM 策略、模块或参考造成的。 |
| 检测到设备Soter服务异常 | 涉及 Soter 服务。这条文案本身不说明失败出在 SELinux，也没有证据表明修改参考文件能修复服务。 |

换 ROM 对照时，应在同一构建上分别记录：系统是否 enforcing、实际应用能否启动和切域、
检测器报告的是异常还是没有读到结果。三者可以不一致。仓库没有 MagicOS 静态参考，
不能拿 HyperOS 或 ColorOS 的文件当作 MagicOS 原厂基线。

如果是在修应用闪退，最有用的证据是同一 ROM 构建、同一应用版本在参考开启和关闭时的启动
结果，以及同一时刻的退出原因或 SELinux 拒绝记录。只有检测标签变化、没有实际功能差异时，
没有依据把厂商域或授权列为应当删除的项。

- **网络链路、邻居边界：** 这 83 个提交没有改动 `kernel/selinux/sepolicy.c`。
  旧 Android 内核上，分支和 [KernelSU 官方](https://github.com/tiann/KernelSU/blob/339c2ac700e71ed2f33067dab137fc5a74b56725/kernel/selinux/sepolicy.c#L984-L1004)
  在复制策略时都保留适用的原有 Netlink 权限配置。[Android 内核](https://android.googlesource.com/kernel/common/+/35a7845718734ae638b85b420534cb859498dab6)
  后续将链路检查迁移到逐消息权限；[平台策略](https://android.googlesource.com/platform/system/sepolicy/+/43e4494a5a78317819dcc2766a11927c12ef3dfd/private/app_neverallows.te#149)
  也区分应用域。报告列出两项特征，不等于证明应用读到了网络数据，更不能单凭标签归因于 KSU。
- **策略类型、系统服务可执行内存、策略兼容异常：** 这些是不同的观察。KSU 会给实际策略添加
  进程域和文件类型；设备的 ROM 和模块也可能贡献规则。没有原始判定、ROM 构建和检测器版本，
  不能断言截图里的 Xposed 类型或可执行内存权限由哪一方加入，也不能从这些文字推断执行过计时检测。
- **上游的 SELinux 计时修复：** [#3877](https://github.com/tiann/KernelSU/pull/3877) 和
  [#3936](https://github.com/tiann/KernelSU/pull/3936) 对应提交均在本分支历史中。
  当前 fork 保留了独立的参考 SID 表，对已知活动应用目标仍使用原生校验。历史上合入提交不代表
  当前实现与上游逐条相同，也没有同设备测量可以证明计时信号已经消失。

公开资料的可验证范围也不同：

| 来源 | 资料能说明什么 |
| --- | --- |
| [HunterUpdate 作者仓库](https://github.com/w296488320/HunterUpdate/tree/eda6ba8e470d558ec34d6ffe7e0035662f7ddf37) | 该快照发布了文件名标为 v6.72 的 APK。README 只有标题，没有说明截图中每个判断的实现。 |
| [Native Detector v7.7.0](https://github.com/reveny/Android-Native-Root-Detector/releases/tag/v7.7.0) | 作者分别列出异常环境、LSPosed 和 Zygisk 检查的变化；不同版本的报告不能直接互换。 |
| [Duck Detector 作者说明](https://github.com/eltavine/Duck-Detector-Refactoring/blob/38aa6932689f9fa5ed8ad3d540f27eb6286be8fa/README_ZH.md) | 综合 SELinux、内核、挂载和内存等证据，区分未观察到异常、检查不受支持和执行错误。 |
| [RootBeer](https://github.com/scottyab/rootbeer#root-checks) | 作者将本地检查视作线索，也列出厂商 ROM 导致误报的例子。 |
| [Android Key Attestation](https://developer.android.com/privacy-and-security/security-key-attestation) | 密钥与启动状态有独立的证明机制。本地 SELinux 查询测试不能替代证明链的验证。 |

对照报告时，应留下检测器版本和完整报告、ROM 与内核构建号、实际加载的 KSU/SUSFS 版本、
参考模式及对照设备或原厂基线。只更新 Manager APK 不会替换已经运行的内核。
