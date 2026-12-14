# 打码助手 (Avatar Masker)

纯本地离线运行的截图隐私打码小工具，自动识别社交媒体/聊天截图中的 **头像** 与 **用户名** 并一键打码。

## 下载最新版本（v0.2.0）

前往 [Releases 页面](https://github.com/Q3yp/avatar-masker-releases/releases/latest) 或直接下载对应平台安装包：

| 平台 | 安装包 | 说明 |
| --- | --- | --- |
| **macOS (Apple Silicon M1/M2/M3/M4)** | [AvatarMasker-macos-arm64.dmg](https://github.com/Q3yp/avatar-masker-releases/releases/download/v0.2.0/AvatarMasker-macos-arm64.dmg) | 拖进「应用程序」即可使用（[ZIP 版](https://github.com/Q3yp/avatar-masker-releases/releases/download/v0.2.0/AvatarMasker-macos-arm64.zip)） |
| **Windows x64 (x86_64)** | [AvatarMasker-windows-x64.zip](https://github.com/Q3yp/avatar-masker-releases/releases/download/v0.2.0/AvatarMasker-windows-x64.zip) | 绿色便携版，解压后双击 `avatar-masker.exe` 运行 |

## 核心功能

- **纯本地离线推理**：不上传任何图片，内置轻量化检测模型，支持高分辨率桌面截图与手机长图分块识别；
- **快捷截图自动打码**：后台常驻托盘，支持自定义全局截图快捷键，截完自动打码写入剪贴板并弹出极简悬浮预览条；
- **丰富打码样式**：支持 **马赛克**（粒度/灰度可调）、**2×2 原色大色块**（2×2/3×3/4×4）、**柔边毛玻璃**、**高斯模糊**、**纯色**（含 HSV 调色盘）；
- **无损图库与快速微调**：单击任意图库/预览缩略图即进入编辑界面，左键点框取消误检、拖框手动补码；
- **批量打码与本批预览**：支持拖入多张图片或文件夹批量导出，完成后自动切入图库「本批预览」，在编辑页内支持 `←` / `→` 翻页微调并自动同步回导出文件。

## 首次使用提示

### macOS
应用使用本地 ad-hoc 签名，首次打开若系统提示“无法验证开发者”或“已损坏”，将其拖入「应用程序」后在终端执行一次：

```bash
xattr -cr /Applications/AvatarMasker.app
```

首次使用区域截图需在「系统设置 → 隐私与安全性 → 录屏与系统录音」中勾选 **打码助手**。

### Windows x64
解压整个压缩包后双击 `AvatarMasker\avatar-masker.exe` 运行，请保持 `avatar-masker.exe` 与 `yolox_tiny_masker.onnx` 位于同一目录下。
