#!/usr/bin/env python3
"""
生成虚构的演示包（IPA / APK），用于演练 app-size-audit。
所有数据均为程序生成的伪随机字节，与任何真实 App 无关。

用法：
  python3 make_demo_packages.py --out-dir /tmp/demo-packages
"""
from __future__ import annotations

import argparse
import os
import plistlib
import random
import zipfile

APP = "DemoCarApp.app"
BUNDLE_ID = "com.example.democarapp"


def blob(seed: str, size: int) -> bytes:
    """确定性伪随机字节（不可压缩，模拟真实二进制体积）。"""
    rnd = random.Random(seed)
    return rnd.randbytes(size)


def add(zf, name, data, compress=zipfile.ZIP_DEFLATED):
    zi = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
    zi.compress_type = compress
    zi.external_attr = 0o644 << 16
    zf.writestr(zi, data)


def info_plist(version: str) -> bytes:
    return plistlib.dumps(
        {
            "CFBundleName": "DemoCarApp",
            "CFBundleDisplayName": "Demo Car",
            "CFBundleIdentifier": BUNDLE_ID,
            "CFBundleExecutable": "DemoCarApp",
            "CFBundleShortVersionString": version,
            "CFBundleVersion": "100",
            "MinimumOSVersion": "15.0",
        },
        fmt=plistlib.FMT_BINARY,
    )


def strings_file(text: str) -> bytes:
    return ('"app.name" = "%s";\n' % text).encode("utf-8")


def make_ipa_v1(path: str):
    bg = blob("bg-home-v1", 420 * 1024)
    with zipfile.ZipFile(path, "w") as zf:
        p = "Payload/%s/" % APP
        add(zf, p + "Info.plist", info_plist("1.0"))
        add(zf, p + "DemoCarApp", blob("main-v1", 900 * 1024))
        add(zf, p + "Assets.car", blob("assets-v1", 350 * 1024))
        add(zf, p + "AppIcon60x60@2x.png", blob("icon-v1", 40 * 1024))
        add(zf, p + "bg_home.png", bg, compress=zipfile.ZIP_STORED)
        add(zf, p + "banner.png", blob("banner-v1", 210 * 1024), compress=zipfile.ZIP_STORED)
        add(zf, p + "DuplicateCopy/bg_home_copy.png", bg, compress=zipfile.ZIP_STORED)
        add(zf, p + "en.lproj/Localizable.strings", strings_file("Demo Car"))
        add(zf, p + "zh-Hans.lproj/Localizable.strings", ('"app.name" = "演示车辆";\n"vehicle.title" = "我的爱车";\n"remote.ac" = "远程空调";\n').encode("utf-8"))
        add(zf, p + "ja.lproj/Localizable.strings", ('"app.name" = "デモカー";\n').encode("utf-8"))
        add(zf, p + "Frameworks/Alamofire.framework/Alamofire", blob("alamofire", 260 * 1024))
        add(zf, p + "Frameworks/Alamofire.framework/Info.plist", info_plist("1.0"))
        add(zf, p + "Frameworks/WeChatSDK.framework/WeChatSDK", blob("wechat", 1200 * 1024))
        add(zf, p + "Frameworks/WeChatSDK.framework/Info.plist", info_plist("1.0"))
        add(zf, p + "Frameworks/libswiftCore.dylib", blob("swiftcore", 300 * 1024))
        add(zf, p + "Frameworks/libswift_Concurrency.dylib", blob("swiftconc", 120 * 1024))
        add(zf, p + "Frameworks/DemoSDK.framework/DemoSDK", blob("demosdk", 180 * 1024))
        add(zf, p + "Frameworks/DemoSDK.framework/Info.plist", info_plist("1.0"))
        add(zf, p + "Frameworks/DemoSDK.framework/Modules/DemoSDK.swiftmodule/arm64-apple-ios.swiftmodule", blob("swiftmod-v1", 120 * 1024))
        add(zf, p + "Debug/DemoCarApp.swiftmodule", blob("debugmod-v1", 90 * 1024))
        add(zf, p + "_CodeSignature/CodeResources", b"<?xml version=\"1.0\"?><plist version=\"1.0\"><dict/></plist>")
        add(zf, p + "embedded.mobileprovision", blob("profile", 8 * 1024))


def make_ipa_v2(path: str):
    with zipfile.ZipFile(path, "w") as zf:
        p = "Payload/%s/" % APP
        add(zf, p + "Info.plist", info_plist("1.1"))
        add(zf, p + "DemoCarApp", blob("main-v2", 950 * 1024))
        add(zf, p + "Assets.car", blob("assets-v2", 380 * 1024))
        add(zf, p + "AppIcon60x60@2x.png", blob("icon-v1", 40 * 1024))
        add(zf, p + "bg_home.png", blob("bg-home-v2", 700 * 1024), compress=zipfile.ZIP_STORED)
        add(zf, p + "promo_banner@3x.png", blob("promo-v2", 480 * 1024), compress=zipfile.ZIP_STORED)
        add(zf, p + "en.lproj/Localizable.strings", strings_file("Demo Car"))
        add(zf, p + "zh-Hans.lproj/Localizable.strings", ('"app.name" = "演示车辆";\n"vehicle.title" = "我的爱车";\n"remote.ac" = "远程空调";\n').encode("utf-8"))
        add(zf, p + "ja.lproj/Localizable.strings", blob("ja-strings-v2", 20 * 1024))
        add(zf, p + "Frameworks/Alamofire.framework/Alamofire", blob("alamofire", 260 * 1024))
        add(zf, p + "Frameworks/Alamofire.framework/Info.plist", info_plist("1.0"))
        add(zf, p + "Frameworks/WeChatSDK.framework/WeChatSDK", blob("wechat", 1200 * 1024))
        add(zf, p + "Frameworks/WeChatSDK.framework/Info.plist", info_plist("1.0"))
        add(zf, p + "Frameworks/AdSDK.framework/AdSDK", blob("adsdk-v2", 700 * 1024))
        add(zf, p + "Frameworks/AdSDK.framework/Info.plist", info_plist("1.0"))
        add(zf, p + "Frameworks/AdSDK.framework/Modules/AdSDK.swiftmodule/arm64-apple-ios.swiftmodule", blob("adsdk-mod", 60 * 1024))
        add(zf, p + "Frameworks/libswiftCore.dylib", blob("swiftcore", 300 * 1024))
        add(zf, p + "Frameworks/libswift_Concurrency.dylib", blob("swiftconc", 120 * 1024))
        add(zf, p + "Frameworks/DemoSDK.framework/DemoSDK", blob("demosdk", 180 * 1024))
        add(zf, p + "Frameworks/DemoSDK.framework/Info.plist", info_plist("1.0"))
        add(zf, p + "Frameworks/DemoSDK.framework/Modules/DemoSDK.swiftmodule/arm64-apple-ios.swiftmodule", blob("swiftmod-v1", 120 * 1024))
        add(zf, p + "Debug/DemoCarApp.swiftmodule", blob("debugmod-v2", 140 * 1024))
        add(zf, p + "_CodeSignature/CodeResources", b"<?xml version=\"1.0\"?><plist version=\"1.0\"><dict/></plist>")
        add(zf, p + "embedded.mobileprovision", blob("profile", 8 * 1024))


def make_apk(path: str):
    bg = blob("apk-bg", 220 * 1024)
    with zipfile.ZipFile(path, "w") as zf:
        add(zf, "AndroidManifest.xml", blob("manifest", 6 * 1024))
        add(zf, "classes.dex", blob("dex1", 500 * 1024))
        add(zf, "classes2.dex", blob("dex2", 200 * 1024))
        add(zf, "resources.arsc", blob("arsc", 120 * 1024))
        add(zf, "lib/arm64-v8a/libdemo.so", blob("so-demo-64", 700 * 1024))
        add(zf, "lib/arm64-v8a/libwechat.so", blob("so-wx-64", 500 * 1024))
        add(zf, "lib/armeabi-v7a/libdemo.so", blob("so-demo-32", 650 * 1024))
        add(zf, "lib/armeabi-v7a/libwechat.so", blob("so-wx-32", 480 * 1024))
        add(zf, "res/drawable/bg.png", bg, compress=zipfile.ZIP_STORED)
        add(zf, "res/drawable/icon.png", blob("apk-icon", 30 * 1024), compress=zipfile.ZIP_STORED)
        add(zf, "res/layout/main.xml", b"<LinearLayout/>")
        add(zf, "assets/config.json", b'{"env":"demo"}')
        add(zf, "assets/copy_bg.png", bg, compress=zipfile.ZIP_STORED)
        add(zf, "META-INF/MANIFEST.MF", b"Manifest-Version: 1.0\n")


def main():
    parser = argparse.ArgumentParser(description="生成虚构的演示 IPA / APK（仅用于 Skill 演示）")
    parser.add_argument("--out-dir", required=True, help="输出目录")
    args = parser.parse_args()
    os.makedirs(args.out_dir, exist_ok=True)
    outputs = [
        (os.path.join(args.out_dir, "DemoCarApp-1.0.ipa"), make_ipa_v1),
        (os.path.join(args.out_dir, "DemoCarApp-1.1.ipa"), make_ipa_v2),
        (os.path.join(args.out_dir, "DemoCarApp-1.0.apk"), make_apk),
    ]
    for path, fn in outputs:
        fn(path)
        print("生成 %s（%d 字节）" % (path, os.path.getsize(path)))


if __name__ == "__main__":
    main()
