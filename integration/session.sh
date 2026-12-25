#!/bin/sh
# Runs a command inside a private, headless GNOME session with this copy of the
# extension loaded. Nothing in your own session, settings or home is touched.
# usage: integration/session.sh [command...]
set -e

root=$(cd "$(dirname "$0")/.." && pwd)

if [ -z "$TEST_SESSION" ]; then
    work=$(mktemp -d "${TMPDIR:-/tmp}/gdm.XXXXXX")
    mkdir -m 700 "$work/run"
    mkdir -p "$work/home/.local/share/gnome-shell/extensions" "$work/logs"
    cp -r "$root/extension" "$work/home/.local/share/gnome-shell/extensions/computer-use@local"
    status=0
    env -i PATH="$PATH" LANG=C.UTF-8 USER="$USER" HOME="$work/home" XDG_RUNTIME_DIR="$work/run" \
        XDG_CURRENT_DESKTOP=GNOME XDG_SESSION_TYPE=wayland XDG_DATA_DIRS=/usr/local/share:/usr/share \
        TEST_SESSION="$work" TEST_MONITORS="${TEST_MONITORS:-1280x800}" \
        PYTHONDONTWRITEBYTECODE=1 DEBUGGER="$DEBUGGER" \
        dbus-run-session -- "$root/integration/session.sh" "$@" 3>&2 2>"$work/logs/bus" || status=$?
    if [ -n "$KEEP" ] || [ $status -ne 0 ]; then
        echo "Session files kept in $work" >&2
    else
        rm -rf "$work" 2>/dev/null || { sleep 1; rm -rf "$work"; }
    fi
    exit $status
fi

cleanup() {
    kill $shell $manager $pipewire $system 2>/dev/null || true
    wait 2>/dev/null || true
}
trap cleanup EXIT

# an empty system bus, so nothing here can reach your login session or hardware
dbus-daemon --session --nofork --nopidfile --address="unix:path=$TEST_SESSION/system" & system=$!
export DBUS_SYSTEM_BUS_ADDRESS="unix:path=$TEST_SESSION/system"

gsettings set org.gnome.shell enabled-extensions "['computer-use@local']"
gsettings set org.gnome.shell welcome-dialog-last-shown-version 99
gsettings set org.gnome.desktop.interface enable-animations true
# the test pointer starts in the corner that opens the overview
gsettings set org.gnome.desktop.interface enable-hot-corners false
# do not disturb: keeps other banners away, and questions must get through anyway
gsettings set org.gnome.desktop.notifications show-banners false
gsettings set org.gnome.desktop.screensaver lock-enabled false
gsettings set org.gnome.desktop.session idle-delay 0

pipewire >"$TEST_SESSION/logs/pipewire" 2>&1 & pipewire=$!
# only the linking policy: your real cameras, sound cards and Bluetooth stay alone
wireplumber --profile policy >"$TEST_SESSION/logs/wireplumber" 2>&1 & manager=$!

monitors=""
for size in $TEST_MONITORS; do
    monitors="$monitors --virtual-monitor $size"
done
# unsafe mode only opens org.gnome.Shell.Eval, which the tests use to press GNOME's buttons
$DEBUGGER gnome-shell --headless --unsafe-mode --no-x11 --wayland-display wayland-test $monitors \
    >"$TEST_SESSION/logs/shell" 2>&1 & shell=$!
export WAYLAND_DISPLAY=wayland-test
dbus-update-activation-environment WAYLAND_DISPLAY XDG_CURRENT_DESKTOP

tries=0
until gdbus introspect --session --dest org.gnome.Shell --object-path /local/ComputerUse 2>/dev/null \
        | grep -qF 'interface local.ComputerUse'; do
    tries=$((tries + 1))
    if [ $tries -gt 60 ]; then
        echo "GNOME Shell or the extension did not start:" >&3
        tail -20 "$TEST_SESSION/logs/shell" >&3
        exit 1
    fi
    sleep 0.5
done

# the portal may have been started before the shell was ready for it
bus_pid() {
    gdbus call --session --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus \
        --method org.freedesktop.DBus.GetConnectionUnixProcessID "$1" 2>/dev/null | tr -dc '0-9 ' | awk '{print $NF}'
}
restart_portal() {
    for name in org.freedesktop.portal.Desktop org.freedesktop.impl.portal.desktop.gnome; do
        pid=$(bus_pid $name)
        [ -z "$pid" ] || kill "$pid" 2>/dev/null || true
    done
}
restart_portal

tries=0
until gdbus call --session --dest org.freedesktop.portal.Desktop --object-path /org/freedesktop/portal/desktop \
        --method org.freedesktop.DBus.Properties.Get org.freedesktop.portal.ScreenCast AvailableCursorModes \
        2>/dev/null | grep -q 'uint32 7'; do
    tries=$((tries + 1))
    if [ $tries -gt 80 ]; then
        echo "The portal did not start." >&3
        exit 1
    fi
    [ $((tries % 20)) -ne 0 ] || restart_portal
    sleep 0.25
done

cd "$root"
"$@" 2>&3
