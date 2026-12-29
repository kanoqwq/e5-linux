# 在 GitHub Actions 打正式固件包

Fork 后在 **Actions → Build firmware ZIP → Run workflow** 选择机型。
GitHub 托管 runner 会构建当前提交的内核及 OpenWrt 组件，并调用与本地相同的
`tools/build-release.py package` 验证完整安装包。从该次运行的 **Artifacts**
下载 ZIP、SHA-256 文件和 `BUILD-RUN.json`。

通用 OpenWrt 依赖只编译一次，`all` 会分别组装九款。云端使用仓库内核对过的
精简启动模板、固定提交的公开源码和已锁定的安装器归档。运行时的厂商文件仍由
安装器从目标设备获取。Fork 用户无需填写变量、配置自托管 runner 或上传备份。
模板范围见 [构建输入说明](../tools/ci-templates/README.md)。

## 可选的本地工作区入口

1. Fork 仓库后，在 **Actions** 启用工作流。默认维护分支是 `main`。
2. 在已能本地出包的 Linux 主机或 WSL2 中配置自托管 runner，并添加
   `openwrt-build` 标签。推荐专用 runner，只在自己的可信 fork 中启用。
   runner 用户需要能使用 Docker，正式组包需要通过 `sudo -n` 运行。
3. 在 **Settings → Secrets and variables → Actions → Variables** 中填写路径。
   路径都以 runner 内部看到的 Linux 绝对路径为准。

| 变量 | 用途 |
| --- | --- |
| `OPENWRT_BUILD_REPO` | runner 上准备好的这个仓库检出，含递归初始化的子模块 |
| `OPENWRT_BUILD_WORKSPACE` | 现有编译缓存和组包工作区 |
| `OPENWRT_BUILD_LAYOUT` | 本机输入登记 JSON。省略时读取该检出中的 `tools/build-layout.json` |
| `OPENWRT_GUI_ARTIFACT` | 可选的 Windows 安装器产物目录 |
| `OPENWRT_GUI_MACOS_ARTIFACT` | 可选的 Apple Silicon 安装器产物目录 |
| `OPENWRT_GUI_ANDROID_ARTIFACT` | 可选的 Android 安装器产物目录 |

准备已登记的 OpenWrt 干净根、默认配置归档、各机型 boot/misc 模板、匹配的内核模块、补丁 APK、信息屏原生工具和本地 Docker 基础镜像。安装器可用 `tools/build-release.py prepare-installers` 按版本锁下载到工作区。
具体登记方法见 [本地构建规范](LOCAL-BUILD.zh-CN.md)。构建输入保留在 runner，
Actions 只取当前任务已校验的最终产物。GitHub 托管 runner 没有这里需要的已准备输入。

## 出包

确保本机检出是干净的，并与 GitHub 上本次选择的提交一致。若修改过内核或其他
编译输入，先用本地构建规范里的对应命令更新它们，再启动组包。工作流不会切换本机检出。

进 **Actions → Package from local E5 workspace → Run workflow**，选择
`all` 或 `e5`、`t551m`、`m8`、`t512n`、`yuanhang41s`、`k1`、`lym10k`、`changxing60`、`y60`。
工作流只存入 Artifacts，下载后可用 `sha256sum -c *.zip.sha256` 复核。
失败时保留本机 `out/build-logs/` 和已有的构建现场。

现有 **Build and publish OpenWrt** 工作流仍构建通用主线包。这页的工作流使用本地多机型正式包入口。
