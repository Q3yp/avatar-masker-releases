# Avatar Masker Mobile (Flutter + Shared Rust `masker-core`)

跨平台手机端（Android / iOS）隐私打码应用，直接通过 C-ABI (`dart:ffi`) 复用桌面端同一套 Rust 推理与打码内核 ([masker-core](../app/crates/masker-core) + [masker-ffi](../app/crates/masker-ffi))，内置 **5.11 MB YOLOX-Tiny v4 INT8** 模型，完全离线本地运行。

## 架构特点

- **零重复核心代码**：2D 自适应切块推理、包含度去重 NMS、马赛克（`12–56px` 粒度 + `0–100%` 灰度）/ 高斯模糊 / 纯色打码全部复用 `masker-core`；
- **`ort 2.0.0-rc.15` 原生移动预编译库**：开箱支持 `aarch64-linux-android`（NNAPI/CPU）与 `aarch64-apple-ios`（CoreML/CPU）；
- **微信风极简纯图标界面**：
  - 图库页：极简图标顶栏 + 纯缩略图网格 + 卡片右下角分享/保存/删除浮条；
  - 系统分享直通：在系统截屏后点「分享」选打码助手，直接进入自动打码编辑页；
  - 触摸编辑页：双指缩放、点击任意框开关打码、框选模式手动补码、按住眼睛看原图、底部微信风暗灰纯图标工具栏 + 粒度/灰度/灵敏度调节条。

## 一键打包

- **Android APK**（需 Flutter SDK + Android SDK/NDK + `cargo-ndk`）：
  ```bash
  bash mobile/scripts/build_android.sh
  ```
- **iOS**（需 macOS + Xcode + Flutter SDK）：
  ```bash
  bash mobile/scripts/build_ios.sh
  ```
