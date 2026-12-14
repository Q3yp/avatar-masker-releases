# 打码助手 (Avatar Masker)

纯本地离线运行的跨平台截图隐私打码工具，基于自训 **YOLOX-Tiny @ 640×640（v7）** 模型，自动识别社交媒体/聊天截图中的 **头像 (`avatar`)** 与 **用户名 (`username`)** 并一键打码。

## 下载预编译安装包（v0.2.0）

前往 [Releases 页面](https://github.com/Q3yp/avatar-masker-releases/releases/latest) 或直接下载对应平台安装包：

| 平台 | 安装包 | 说明 |
| --- | --- | --- |
| **macOS (Apple Silicon M1/M2/M3/M4)** | [AvatarMasker-macos-arm64.dmg](https://github.com/Q3yp/avatar-masker-releases/releases/download/v0.2.0/AvatarMasker-macos-arm64.dmg) | 拖进「应用程序」即可使用（[ZIP 版](https://github.com/Q3yp/avatar-masker-releases/releases/download/v0.2.0/AvatarMasker-macos-arm64.zip)） |
| **Windows x64 (x86_64)** | [AvatarMasker-windows-x64.zip](https://github.com/Q3yp/avatar-masker-releases/releases/download/v0.2.0/AvatarMasker-windows-x64.zip) | 绿色便携版，解压后双击 `avatar-masker.exe` 运行 |

## 核心功能

- **纯本地离线推理**：不上传任何图片，支持 2D 自适应重叠分块与 WBF（Weighted Box Fusion）加权融合，高分屏桌面截图与手机长图均可精准识别；
- **快捷截图自动打码**：后台常驻系统托盘，支持自定义全局截图快捷键，截完自动打码写入剪贴板并弹出极简悬浮预览条；
- **5 种打码样式**：**马赛克**（粒度/灰度可调）、**2×2 原色大色块**（2×2/3×3/4×4）、**柔边毛玻璃**、**高斯模糊**、**纯色**（含 HSV 调色盘）；
- **无损图库与快速编辑**：单击任意图库/预览缩略图即进入编辑页，左键点框取消误检、拖框手动补码；
- **批量打码与本批预览**：支持拖入多图或文件夹批量导出，完成后自动切入图库「本批预览」，编辑页支持 `←`/`→` 翻页微调并自动同步回导出文件。

## 模型权重（`weights/`）

本仓库直接提供可离线 CPU 推理的 **YOLOX-Tiny v7** ONNX 模型（输入 `640×640` BGR 浮点 NCHW，输出 `[1, 8400, 7]`，类别 `0=avatar`, `1=username`；Apache 2.0 架构）：

| 文件 | 精度 | 大小 | 推荐用途 |
| --- | --- | --- | --- |
| `weights/yolox_tiny_masker.onnx` | FP32 | 19.3 MB | 桌面端（Windows / macOS / Linux） |
| `weights/yolox_tiny_masker_int8.onnx` | Dynamic INT8 | 5.1 MB | 移动端（Android / iOS）与轻量 CPU |

## 源码结构与本地构建

```text
├── app/
│   └── crates/
│       ├── masker-core/   # 纯 Rust + ort (ONNX Runtime) 2D 分块检测、WBF 融合与 5 种打码渲染核心
│       ├── masker-gui/    # 纯 Rust (egui/eframe) 极简桌面端（Windows / macOS）
│       └── masker-ffi/    # C-ABI 动态/静态库，供 Flutter 移动端通过 dart:ffi 调用
├── mobile/                # Flutter 移动端（Android / iOS），复用 masker-ffi + INT8 ONNX
├── weights/               # YOLOX-Tiny v7 FP32 & Dynamic INT8 ONNX 模型
├── configs/               # YOLOX-Tiny 640×640 训练配置
└── scripts/               # 多平台合成数据渲染、COCO 构建校验、训练与 ONNX 导出脚本
```

### 桌面端本地编译（Rust）
```bash
cd app
cargo test -p masker-core
cargo build --release -p masker-gui
# 运行时确保 weights/yolox_tiny_masker.onnx 与可执行文件同目录或在工作区 weights/ 下
```

### 移动端本地编译（Flutter + Rust FFI）
参见 `mobile/scripts/build_android.sh` 与 `mobile/scripts/build_ios.sh`（将 `weights/yolox_tiny_masker_int8.onnx` 放到 `mobile/assets/models/` 后构建）。

## 首次使用提示

### macOS
应用使用本地 ad-hoc 签名，首次打开若系统提示“无法验证开发者”或“已损坏”，拖入「应用程序」后在终端执行一次：
```bash
xattr -cr /Applications/AvatarMasker.app
```
首次使用区域截图需在「系统设置 → 隐私与安全性 → 录屏与系统录音」中勾选 **打码助手**。

### Windows x64
解压整个压缩包后双击 `AvatarMasker\avatar-masker.exe` 运行，请保持 `avatar-masker.exe` 与 `yolox_tiny_masker.onnx` 位于同一目录。

## License

Apache-2.0（详见 [LICENSE](LICENSE)）。
