#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 1 || $# -gt 2 || ( $# -eq 2 && ! -f "$2" ) ]]; then
    echo "Usage: bash android/tests/startup_smoke.sh ANDROID_SERIAL [APK]" >&2
    exit 2
fi

adb=("${ADB:-adb}" -s "$1")
package=com.tabletagent.local
component="$package/.MainActivity"

crash_count() {
    "${adb[@]}" logcat -d -b crash -s AndroidRuntime:E | awk '
        /Process: com\.tabletagent\.local,/ { count++ }
        END { print count + 0 }
    '
}

main_window_drawn() {
    "${adb[@]}" shell dumpsys window windows | awk '
        /Window #[0-9]+ Window\{/ { main = / com\.tabletagent\.local\/(com\.tabletagent\.local)?\.MainActivity[} ]/ }
        main && /mDrawState=HAS_DRAWN/ { drawn = 1 }
        END { exit !drawn }
    '
}

api=$("${adb[@]}" shell getprop ro.build.version.sdk)
echo "Testing startup on Android API $api"
if [[ $# -eq 2 ]]; then
    "${adb[@]}" install -r "$2"
fi

for launch in 1 2; do
    "${adb[@]}" shell am force-stop "$package"
    crashes_before=$(crash_count)
    "${adb[@]}" shell am start -n "$component"
    deadline=$((SECONDS + 120))
    until main_window_drawn; do
        if (( $(crash_count) > crashes_before || SECONDS >= deadline )); then
            echo "Launch $launch failed before MainActivity drew a window." >&2
            exit 1
        fi
        sleep 2
    done
    sleep 3
    if (( $(crash_count) > crashes_before )) || ! "${adb[@]}" shell pidof "$package" >/dev/null; then
        echo "Launch $launch exited after drawing MainActivity." >&2
        exit 1
    fi
    echo "Launch $launch drew MainActivity and stayed running."
done
