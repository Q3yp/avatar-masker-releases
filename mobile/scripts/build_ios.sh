#!/usr/bin/env bash
set -euo pipefail

# Build iOS app bundling Rust `libmasker_ffi.a` (aarch64-apple-ios) + YOLOX-Tiny v4 INT8 (5.11 MB).
# Run on macOS with Xcode + CocoaPods + Flutter SDK + rustup.

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
APP_DIR="$ROOT/app"
MOBILE_DIR="$ROOT/mobile"

echo "=== 1. Ensuring iOS Rust targets & Flutter iOS scaffolding ==="
rustup target add aarch64-apple-ios aarch64-apple-ios-sim
cd "$MOBILE_DIR"
if [ ! -d "ios" ]; then
  flutter create --platforms=ios --org com.avatarmasker --project-name avatar_masker_mobile .
fi

echo "=== 2. Building Rust masker-ffi staticlib (aarch64-apple-ios) ==="
cd "$APP_DIR"
cargo build --release --target aarch64-apple-ios -p masker-ffi
mkdir -p "$MOBILE_DIR/ios/Frameworks"
cp "$APP_DIR/target/aarch64-apple-ios/release/libmasker_ffi.a" "$MOBILE_DIR/ios/Frameworks/libmasker_ffi.a"
cp "$APP_DIR/crates/masker-ffi/include/masker_ffi.h" "$MOBILE_DIR/ios/Runner/masker_ffi.h"

echo "=== 3. Patching Info.plist photo permissions ==="
PLIST="$MOBILE_DIR/ios/Runner/Info.plist"
/usr/libexec/PlistBuddy -c "Add :NSPhotoLibraryUsageDescription string 需要访问相册以选择截图打码" "$PLIST" 2>/dev/null || true
/usr/libexec/PlistBuddy -c "Add :NSPhotoLibraryAddUsageDescription string 需要保存打码后的截图到相册" "$PLIST" 2>/dev/null || true

echo "=== 4. Fetching Flutter packages ==="
cd "$MOBILE_DIR"
flutter pub get
echo "=== Ready for Xcode signing & build: open ios/Runner.xcworkspace (link ios/Frameworks/libmasker_ffi.a with -force_load) ==="
