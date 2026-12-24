# Izzy Android app

This is an Android/Kivy app adaptation of the uploaded `izzy.py` CLI assistant. The first APK edition includes a touch interface for calculator, unit conversion, local notes, to-do list, phrase translation, password generation, and local admin-password setup. It stores app data in Android's private app storage.

## Build an APK

The easiest reproducible build is the included GitHub Actions workflow: create a GitHub repository, upload these files, then run **Build Izzy APK** from the Actions tab. Download the resulting `izzy-debug-apk` artifact and install the APK on your Android phone (allow installation from that source when Android asks).

For local Linux builds, install Buildozer and its Android build dependencies, then run:

```bash
buildozer android debug
```

The APK will be created under `bin/`.

## Current scope

This is a first Android UI port, not a byte-for-byte wrapper of the command-line app. The original Termux microphone, speech recognition, text-to-speech, vibration, browser integration, background timer, and admin rename/custom-skill flows are not yet wired into the Android UI. The admin password setup screen stores a PBKDF2-HMAC-SHA256 hash with a random salt; the initial UI does not yet gate settings behind an admin login.
