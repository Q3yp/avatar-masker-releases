#!/usr/bin/env bash
set -euo pipefail

# Build Android APK bundling Rust `libmasker_ffi.so` (arm64-v8a) + YOLOX-Tiny v4 INT8 (5.11 MB).
# Requires: rustup + cargo-ndk, Android SDK/NDK, Flutter SDK.

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
APP_DIR="$ROOT/app"
MOBILE_DIR="$ROOT/mobile"

echo "=== 1. Ensuring Android Rust target & Flutter Android scaffolding ==="
rustup target add aarch64-linux-android
cd "$MOBILE_DIR"
if [ ! -d "android" ]; then
  flutter create --platforms=android --org com.avatarmasker --project-name avatar_masker_mobile .
fi

echo "=== 2. Building Rust masker-ffi (aarch64-linux-android -> jniLibs/arm64-v8a) ==="
mkdir -p "$MOBILE_DIR/android/app/src/main/jniLibs"
cd "$APP_DIR"
cargo ndk -t arm64-v8a -P 24 -o "$MOBILE_DIR/android/app/src/main/jniLibs" build --release -p masker-ffi
if [ -n "${ANDROID_NDK_HOME:-}" ]; then
  find "$ANDROID_NDK_HOME/toolchains/llvm/prebuilt" -path "*/aarch64-linux-android/libc++_shared.so" -exec cp {} "$MOBILE_DIR/android/app/src/main/jniLibs/arm64-v8a/" \; -quit
fi

echo "=== 3. Patching AndroidManifest.xml for system Share Sheet (ACTION_SEND) ==="
MANIFEST="$MOBILE_DIR/android/app/src/main/AndroidManifest.xml"
if ! grep -q "android.intent.action.SEND" "$MANIFEST"; then
  python3 - "$MANIFEST" <<'PY'
import sys
from pathlib import Path
p = Path(sys.argv[1])
txt = p.read_text(encoding="utf-8")
intent = """
            <intent-filter>
                <action android:name="android.intent.action.SEND" />
                <category android:name="android.intent.category.DEFAULT" />
                <data android:mimeType="image/*" />
            </intent-filter>
            <intent-filter>
                <action android:name="android.intent.action.SEND_MULTIPLE" />
                <category android:name="android.intent.category.DEFAULT" />
                <data android:mimeType="image/*" />
            </intent-filter>
        </activity>"""
txt = txt.replace("</activity>", intent, 1)
p.write_text(txt, encoding="utf-8")
PY
fi

echo "=== 4. Building Flutter Release APK ==="
cd "$MOBILE_DIR"
flutter pub get
flutter build apk --release --target-platform android-arm64
echo "=== DONE: $MOBILE_DIR/build/app/outputs/flutter-apk/app-release.apk ==="
