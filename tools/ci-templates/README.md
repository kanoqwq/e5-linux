# E5 系列云端组包模板

每个 `.gz` 对应同名机型的已登记原厂模板。使用
`tools/ci-inputs.py profile-template` 从各机型在 `tools/build-layout.json` 登记的
原厂 boot 和 misc 生成。归档只保存既有打包器所需的 Android boot 头、公开
vbmeta 数据、尾部及 32 字节启动控制结构，其他区域全部清零。没有 Android 内核、
initramfs、用户分区、NV 或设备配置。九款各自有模板，未用某一款覆盖其他机型。

`restore-profile` 在 runner 上再次检查模板边界和启动控制 CRC。WPE 所需的三个
历史公开 OpenWrt 软件包由 `sprd-linux-devs/e5-linux` 的 `build-inputs` 发布提供，
对应 SHA-256 固定在 `tools/ci-profile-build.sh`。完整 ZIP 仍经过本地组包器的
机型、模块、文件完整性和安装器检查。
