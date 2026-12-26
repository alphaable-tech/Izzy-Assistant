
[app]

title = Izzy

package.name = izzy
package.domain = org.izzyassistant

source.dir = .

source.include_exts = py,json,png,jpg,jpeg,kv,atlas,txt

version = 1.0.0

requirements = python3,kivy

orientation = portrait

fullscreen = 0

android.permissions = INTERNET

android.api = 35

android.build_tools_version = 35.0.0

# Android 7.0 minimum: Python 3.14 needs API 24.
android.minapi = 24

android.archs = arm64-v8a, armeabi-v7a

android.skip_update = True

[buildozer]

log_level = 2

warn_on_root = 1
