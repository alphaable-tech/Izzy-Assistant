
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

android.api = 36

android.build_tools_version = 36.0.0

android.ndk = 29

android.minapi = 24

android.archs = arm64-v8a, armeabi-v7a

android.skip_update = True

# Use the python-for-android branch containing
# the pip virtual-environment correction.
p4a.branch = develop

[buildozer]

log_level = 2

warn_on_root = 1
