[app]
title = Izzy
package.name = izzy
package.domain = org.izzyassistant
source.dir = .
source.include_exts = py,json,png,jpg,kv
version = 1.0.0
requirements = python3,kivy
orientation = portrait
fullscreen = 0
icon.filename = assets/izzy.png
android.permissions = INTERNET
android.api = 35
android.build_tools_version = 35.0.0
android.skip_update = False
android.minapi = 23
android.archs = arm64-v8a, armeabi-v7a

[buildozer]
log_level = 2
warn_on_root = 1
