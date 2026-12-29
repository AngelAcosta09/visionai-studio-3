#!/usr/bin/env bash
# Hito M8 (§7): empaquetado nativo de Saturn para macOS Apple Silicon (arm64):
#   1) Compila `SaturnApp` en modo Release optimizado.
#   2) Genera el icono `Saturn.icns` (planeta anillado Saturn en Aurora) con CoreGraphics + iconutil.
#   3) Ensambla `dist/Saturn.app` con `Info.plist` nativo (macOS 14+, HiDPI) y firma ad-hoc.
#   4) Empaqueta el instalador comprimido `dist/Saturn-macOS-arm64.dmg` con enlace a /Applications.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DIST="$ROOT/dist"
APP_BUNDLE="$DIST/Saturn.app"
DMG_PATH="$DIST/Saturn-macOS-arm64.dmg"
ICONSET="$DIST/Saturn.iconset"
VERSION="${SATURN_VERSION:-3.2.0}"

echo "== 1/4 Compilando SaturnApp (Release arm64)..."
cd "$ROOT"
swift build -c release --product SaturnApp

BIN_PATH="$(swift build -c release --show-bin-path)/SaturnApp"
if [ ! -x "$BIN_PATH" ]; then
    echo "ERROR: binario Release no encontrado en $BIN_PATH" >&2
    exit 1
fi

echo "== 2/4 Generando icono Saturn.icns..."
rm -rf "$ICONSET" "$APP_BUNDLE" "$DMG_PATH"
mkdir -p "$ICONSET" "$APP_BUNDLE/Contents/MacOS" "$APP_BUNDLE/Contents/Resources"

ICON_GEN_SWIFT="$(mktemp /tmp/saturn_icon_gen.XXXXXX.swift)"
trap 'rm -f "$ICON_GEN_SWIFT"' EXIT
cat > "$ICON_GEN_SWIFT" <<'SWIFT'
import CoreGraphics
import Foundation
import ImageIO

let outDir = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
let specs: [(String, Int)] = [
    ("icon_16x16.png", 16), ("icon_16x16@2x.png", 32),
    ("icon_32x32.png", 32), ("icon_32x32@2x.png", 64),
    ("icon_128x128.png", 128), ("icon_128x128@2x.png", 256),
    ("icon_256x256.png", 256), ("icon_256x256@2x.png", 512),
    ("icon_512x512.png", 512), ("icon_512x512@2x.png", 1024),
]

func renderIcon(size: Int) -> CGImage? {
    let s = CGFloat(size)
    guard let space = CGColorSpace(name: CGColorSpace.sRGB),
          let ctx = CGContext(
              data: nil, width: size, height: size, bitsPerComponent: 8, bytesPerRow: 0,
              space: space, bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue)
    else { return nil }

    // Squircle oscuro Aurora (#1A1626 → #2A2140)
    let pad = s * 0.08
    let bgRect = CGRect(x: pad, y: pad, width: s - pad * 2, height: s - pad * 2)
    let radius = bgRect.width * 0.225
    let bgPath = CGPath(roundedRect: bgRect, cornerWidth: radius, cornerHeight: radius, transform: nil)
    ctx.saveGState()
    ctx.addPath(bgPath)
    ctx.clip()
    let bgColors = [
        CGColor(colorSpace: space, components: [0.102, 0.086, 0.149, 1.0])!,
        CGColor(colorSpace: space, components: [0.200, 0.145, 0.320, 1.0])!,
    ] as CFArray
    if let grad = CGGradient(colorsSpace: space, colors: bgColors, locations: [0.0, 1.0]) {
        ctx.drawLinearGradient(grad, start: CGPoint(x: 0, y: s), end: CGPoint(x: s, y: 0), options: [])
    }
    ctx.restoreGState()

    let center = CGPoint(x: s * 0.5, y: s * 0.5)
    let planetR = s * 0.23

    // Anillo trasero inclinado
    ctx.saveGState()
    ctx.translateBy(x: center.x, y: center.y)
    ctx.rotate(by: -0.34)
    ctx.setStrokeColor(red: 0.718, green: 0.624, blue: 0.878, alpha: 0.92)
    ctx.setLineWidth(max(1.5, s * 0.048))
    ctx.strokeEllipse(in: CGRect(x: -s * 0.38, y: -s * 0.12, width: s * 0.76, height: s * 0.24))
    ctx.restoreGState()

    // Esfera Saturno con degradado lavanda Aurora
    let planetRect = CGRect(x: center.x - planetR, y: center.y - planetR, width: planetR * 2, height: planetR * 2)
    ctx.saveGState()
    ctx.addEllipse(in: planetRect)
    ctx.clip()
    let pColors = [
        CGColor(colorSpace: space, components: [0.85, 0.78, 0.98, 1.0])!,
        CGColor(colorSpace: space, components: [0.624, 0.525, 0.839, 1.0])!,
        CGColor(colorSpace: space, components: [0.35, 0.26, 0.56, 1.0])!,
    ] as CFArray
    if let pGrad = CGGradient(colorsSpace: space, colors: pColors, locations: [0.0, 0.55, 1.0]) {
        ctx.drawRadialGradient(
            pGrad,
            startCenter: CGPoint(x: center.x - planetR * 0.3, y: center.y + planetR * 0.35),
            startRadius: planetR * 0.05,
            endCenter: center,
            endRadius: planetR * 1.15,
            options: [.drawsAfterEndLocation])
    }
    ctx.restoreGState()

    // Semianillo frontal
    ctx.saveGState()
    ctx.translateBy(x: center.x, y: center.y)
    ctx.rotate(by: -0.34)
    ctx.clip(to: CGRect(x: -s * 0.5, y: -s * 0.5, width: s, height: s * 0.5))
    ctx.setStrokeColor(red: 0.925, green: 0.918, blue: 0.965, alpha: 0.95)
    ctx.setLineWidth(max(1.5, s * 0.046))
    ctx.strokeEllipse(in: CGRect(x: -s * 0.38, y: -s * 0.12, width: s * 0.76, height: s * 0.24))
    ctx.restoreGState()

    return ctx.makeImage()
}

for (name, px) in specs {
    guard let img = renderIcon(size: px),
          let dest = CGImageDestinationCreateWithURL(
              outDir.appendingPathComponent(name) as CFURL, "public.png" as CFString, 1, nil)
    else { exit(1) }
    CGImageDestinationAddImage(dest, img, nil)
    guard CGImageDestinationFinalize(dest) else { exit(1) }
}
SWIFT

swift "$ICON_GEN_SWIFT" "$ICONSET"
iconutil -c icns "$ICONSET" -o "$APP_BUNDLE/Contents/Resources/Saturn.icns"
rm -rf "$ICONSET"

echo "== 3/4 Ensamblando Saturn.app + recursos SPM + firma ad-hoc..."
cp "$BIN_PATH" "$APP_BUNDLE/Contents/MacOS/SaturnApp"
chmod +x "$APP_BUNDLE/Contents/MacOS/SaturnApp"
BIN_DIR="$(dirname "$BIN_PATH")"
if [ -d "$BIN_DIR/SaturnMac_SaturnApp.bundle" ]; then
    cp -R "$BIN_DIR/SaturnMac_SaturnApp.bundle" "$APP_BUNDLE/Contents/Resources/"
fi
if [ -d "$ROOT/Sources/SaturnApp/Resources" ]; then
    cp -R "$ROOT/Sources/SaturnApp/Resources" "$APP_BUNDLE/Contents/Resources/"
fi

cat > "$APP_BUNDLE/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>CFBundleDevelopmentRegion</key>
    <string>es</string>
    <key>CFBundleExecutable</key>
    <string>SaturnApp</string>
    <key>CFBundleIconFile</key>
    <string>Saturn</string>
    <key>CFBundleIdentifier</key>
    <string>com.saturn.macos</string>
    <key>CFBundleInfoDictionaryVersion</key>
    <string>6.0</string>
    <key>CFBundleName</key>
    <string>Saturn</string>
    <key>CFBundleDisplayName</key>
    <string>Saturn</string>
    <key>CFBundlePackageType</key>
    <string>APPL</string>
    <key>CFBundleShortVersionString</key>
    <string>${VERSION}</string>
    <key>CFBundleVersion</key>
    <string>${VERSION}</string>
    <key>LSMinimumSystemVersion</key>
    <string>14.0</string>
    <key>NSHighResolutionCapable</key>
    <true/>
    <key>NSPrincipalClass</key>
    <string>NSApplication</string>
    <key>LSApplicationCategoryType</key>
    <string>public.app-category.photography</string>
    <key>NSAppTransportSecurity</key>
    <dict>
        <key>NSAllowsLocalNetworking</key>
        <true/>
        <key>NSAllowsArbitraryLoads</key>
        <true/>
    </dict>
</dict>
</plist>
PLIST

codesign --force --deep --sign - "$APP_BUNDLE"

echo "== 4/4 Creando instalador DMG..."
STAGE_DIR="$(mktemp -d /tmp/saturn_dmg_stage.XXXXXX)"
trap 'rm -rf "$STAGE_DIR" "$ICON_GEN_SWIFT"' EXIT
cp -R "$APP_BUNDLE" "$STAGE_DIR/Saturn.app"
ln -s /Applications "$STAGE_DIR/Applications"
hdiutil create -volname "Saturn" -srcfolder "$STAGE_DIR" -ov -format UDZO "$DMG_PATH" >/dev/null

echo "== Empaquetado completo:"
ls -lh "$APP_BUNDLE/Contents/MacOS/SaturnApp" "$DMG_PATH"
