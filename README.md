# DS Bot iOS 无签名构建

用 GitHub Actions 从 [DS Bot 上游正式版本](https://github.com/Fei-Craft/DS-Bot/releases)编译 arm64 真机 IPA。构建出的包保留 `io.github.fei2411.dsbot`，可用与设备匹配的材料签名后安装。

- 从 [Releases](https://github.com/nympheon/DS-Bot/releases) 下载 `DS-Bot-<版本>-iOS-Unsigned.ipa`。发布说明列有上游提交和文件 SHA-256。
- 每 5 分钟检查上游最新正式版。相同上游版本与提交已发布成功时跳过编译。
- 到 [Actions](https://github.com/nympheon/DS-Bot/actions/workflows/unsigned-ios.yml) 的 **Build unsigned iOS IPA → Run workflow** 可以立即检查最新版本，也可以填写 `v0.4.5` 这样的正式标签补打旧版。

`ipa-build` 分支负责构建，`main` 分支保存 fork 的上游源码。检查与编译使用公开仓库的标准 `ubuntu-latest` 和 `xcode-27`。未签名 IPA 发布到此 fork 的 Release，证书与描述文件在本机签名时使用。
