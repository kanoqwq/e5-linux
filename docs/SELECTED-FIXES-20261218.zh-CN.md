# 2026-12-18：Pro 问题的 E5 扩散检查与 SIPA 尾部填充

本轮修改源码并完成离线检查；本次提交不包含新固件 ZIP，也未部署设备。更新记录见 [changelog](CHANGELOG-20261218.zh-CN.md)。

## 共性问题检查

- [Pro #20](https://github.com/kanoqwq/u30pro_openwrt/issues/20)：E5 已将流量查询、保存和清空绑定到明确的 slot，表单换卡会刷新。本轮不重复改写；真实浏览器在 390、1280 像素下通过套餐／计数独立、延迟响应及确认期间换卡检查。
- [Pro PR #18](https://github.com/kanoqwq/u30pro_openwrt/pull/18)：E5 的 `90-e5`、`91-e5-wireless`、`93-e5-luci` 已有 `configured.network`、`configured.wireless`、`configured.luci` 标记。保留配置安装保留 `/etc/e5`，不重放网络、无线、语言和主题默认值，不套用 MU300 的首次初始化标记。
- [Pro #21](https://github.com/kanoqwq/u30pro_openwrt/issues/21)：E5 无 Pro 的已启用默认 AP 模板；SSID／密码使用独立、带引号的 UCI 参数。未发现对应根因，不修改。
- [Pro PR #22](https://github.com/kanoqwq/u30pro_openwrt/pull/22)：`openwrt/build-rootfs.sh` 已调用 `build-uhttpd.sh` 并传递选定缓存目录，不重复添加。

## SIPA

采纳 [dikeckaan/mu300-linux PR #577](https://github.com/dikeckaan/mu300-linux/pull/577)（6jjvv6c56r-droid）的 IP 长度 `8 mod 16` 尾部填充方案，感谢其定位及社区实测证据。

`devices/common/sipa-tx-tail.patch` 加入 `devices/common/sipa.py` 的共用补丁序列；E5 系列继续使用各机型原有 prepare 路径，不以另一个型号的内核替代。

- 默认启用 `sipa_eth.tx_tail`；只为满足条件的 IP 包追加四个零字节，IP 长度不变。
- 在取校验和指针之前处理可能移动数据的缓冲扩展；沿用原有 linearize、COW 和发送所有权处理。
- BUSY 重试前撤回填充及合成以太网头，恢复原校验和；TX 字节统计保持原长度。
- `tx_tail_count` 使用原子计数，只记录成功提交的填充包。

**按维护者最后指示，未运行 SIPA 功能、性能或实机测试，也未加载模块。** 当前依据为社区报告；本轮没有新 Image／模块产物，后续正式构建必须带上新补丁。Pro 不加入此补丁。

已存在的触摸缺失显示修复保持原样，未在本轮重新部署。

提交前复核：`out/build-logs/20261218-154849-precommit-screen-review-77619/command.log`，21 项原生屏幕用例通过，无跳过；E5 自身的双卡浏览器回归通过。
