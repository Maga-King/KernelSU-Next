# LKM 参考策略

在 Actions 的 **Build LKM for KernelSU** 点 Run workflow。勾选“启用静态 SELinux 参考策略”，再从 OriginOS、ColorOS17、HyperOS 里选一个。默认不勾选，仍用原来的动态备份。运行时也要开启管理器的 SELinux Hide。

需要可以直接安装的管理器 APK 时，运行 **Build Manager**，同样选开关和策略。`manager_variant` 选 `spoofed` 就只编伪装版；只要 APK 时不用勾额外桌面 ksud。策略选择会传到所有 LKM，再经 ksud 嵌入 APK，不是仅给管理器改个标记。APK 的 `assets/selinux-reference.json` 也记录本次选择。

OriginOS 沿用 `kernel/feature/reference.policy`，没有改动，也没有挪走；ColorOS17 和 HyperOS 放在本目录。脚本通过 `KSU_REFERENCE_POLICY` 指向所选文件，不会把它覆盖回 OriginOS 的文件。ARM64 和 x86_64 都收到相同选择，artifact 里附 `selinux-reference.json`，可查看来源和 SHA-256。

ColorOS17 来自 PJZ110_17.0.0.103(CN01) 的五分区静态 CIL。仓库内的 HyperOS 参考自 2026-11-29 起改为小米 madrid/M154FF `OS4.0.31.0.XEOCNXM` 的查询视图：输入仍是固件 init 喂给 secilc 的十份分区 CIL，vendor 映射 202404；先删掉该构建不成立的 1,507 条 neverallow/neverallowx 断言，再按 `kernel/feature/static-reference-README.txt` 的既定配方删掉全部 50 个 `typepermissive` 标记与 `system_server`、`system_server_startup` 的 `process:execmem`，其余授权不动。两份参考的输入及哈希见 [ColorOS17 构建记录](coloros17-audit.json)和 [HyperOS 构建记录](hyperos-audit.json)；HyperOS 的逐条删除清单在 [清洗记录](hyperos-madrid-20261129-wash.json)。被替换的 DNA_HYPER 版本记录保留在 [旧 HyperOS 构建记录](hyperos-dna-hyper-audit.json)。

ColorOS17 和旧的 DNA_HYPER 构建直接使用各自记录的分区输入，用 Android init 的 `-N` 参数跳过构建期 neverallow 检查。二进制回读和重新序列化可以检查策略能否被解析；编译后二进制不保存源码中的 neverallow 断言，这些检查不能证明原始 CIL 通过了断言校验。新的 madrid 参考改为开启断言检查编译：清洗后的输入零断言失败，编译退出码 0，因此它同时满足“能被解析”和“剩下的断言全部成立”。

[2026-11-29 小米 madrid/M154FF 校验记录](hyperos-madrid-20261129-validation.json)审计的是这套输入。机上版本为 HyperOS `OS4.0.31.0.XEOCNXM`，vendor 映射为 202404；固件 init 选择 10 个 CIL，编译策略格式为 30。未改动的输入用 Android 17 AOSP 编译器开启断言检查时，在 1,507 个源码位置报错；清洗后重新编译通过，产物即本目录的 `hyperos.policy`。

与原样输入加 `-N` 的同一次构建相比，成品只有三类差别：只被删掉的断言引用的 11 个 `typeattribute` 不再写入（类型与属性总数 6,618 → 6,607）、50 个 permissive 标记被删除、两个系统域的 `execmem` 权限被移除。访问向量表条目（183,630）、类（108）、角色、用户、策略能力和类到权限映射完全未变，也没有新增或删除任何 `allow` 组合。这台固件本身把这 50 个域设为 permissive（含 `system_server`、`system_app`、`platform_app`、`priv_app`），那份事实记录在清洗记录里；参考故意不带这些标记，所以从参考回答的查询不会返回 `AVD_FLAGS_PERMISSIVE`。参考同样不含任何 KSU/SUSFS 类型。此次校验没有观察内核实际加载的策略二进制，也未通过独立的厂商签名 OTA 核验来源。

重建流程用 `scripts/hyperos_wash_assertions.py`（删断言）、`scripts/hyperos_query_view.py`（删 permissive 标记与系统域 `execmem`）、`scripts/hyperos_wash_verify.py`（核对语句流只差断言）与 `scripts/emit_hyperos_record.py`（生成本目录的清洗记录）；每一步的输入哈希都在清洗记录里。

它们只用于查询参考，不修改系统实际执行权限。内核仍会检查 class 和权限编号的 ABI，不匹配会回退动态备份；选中一种系统并不代表适配该系统的每个版本。

2026-10-21 已移除上游的 `setprocattr` 拦截，并取消查询时向活动 SID 表同步。真实应用域切换由原生 SELinux 和当前 ROM 策略处理，即使参考里缺少该 ROM 的域也不再拦截启动。旧内核或旧 LKM 需要重新编译并更新，单换管理器不会修复内核中的旧代码。应用若根据查询结果自行决定行为，仍可能受到返回值影响。

查询入口读取调用者的真实域，覆盖 `appdomain` 和 `app_zygote`；系统 zygote、其他系统域及多用户的系统 UID 走原生查询。使用应用 zygote 的应用可以在预加载回调中运行代码；具体应用是否使用该路径，需要通过该版本的源码或运行记录确认。

Android 在真正 `setcon()` 前会先调用 `security_check_context()`。为保护启动，`/context` 请求若指定当前 ROM 已知的应用域，交给原始处理器完整验证用户、角色和 MLS；不会只凭类型存在就返回成功，也不会在原生拒绝后改用参考放行。其他上下文、`/access` 权限矩阵和状态查询保留参考视图。模块若把自己的类型加入真实 `appdomain`，该类型也会落入原生上下文校验范围。

如果由其他 workflow 调用 `build-lkm.yml`，传入：

```yaml
with:
  static_selinux_reference: true
  selinux_reference_source: ColorOS17 # OriginOS / ColorOS17 / HyperOS
```

手动编译模块时也可以直接传 `CONFIG_KSU_STATIC_SELINUX_REFERENCE=y` 和所选文件的绝对路径 `KSU_REFERENCE_POLICY=...`。没有传路径时继续使用原来的 OriginOS 参考。
