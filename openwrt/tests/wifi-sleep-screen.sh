#!/bin/sh
# Actual output-power ucode -> private ubusd -> production Wi-Fi sleep owner.
# No input device, DRM device, display or wireless hardware is accessed.
set -eu
mkdir -p "$base/root/tmp/run/e5-infoscreen" "$base/root/sys/class/display/dispc0/device"
printf display > "$base/root/usr/share/unisoc-wifi-sleep/keys"
sed -e "s|'/tmp/run/e5-infoscreen'|'$base/root/tmp/run/e5-infoscreen'|" \
    -e "s|'/sys/class/display/dispc0/device/output_power_ready'|'$base/root/sys/class/display/dispc0/device/output_power_ready'|" \
    -e "s|cursor()|cursor('$base/config')|g" \
    /screen-output-policy > "$base/output-power.uc"
screen() { ucode "$base/output-power.uc" "$1"; sleep 1; }
sleep_at() { printf '%s 0' "$1" > "$base/root/proc/uptime"; refresh; check sleeping true; }
calls() { ubus call fixture get '{}' | jsonfilter -e '@.calls[*]'; }

# No KEY_POWER/evdev reader: screen-on alone must restore netifd and hostapd.
sleep_at 1301
screen off; check sleeping true
screen on; check sleeping false
check state idle
[ "$(calls | grep -c '^up:radio0$')" = 1 ]
screen on; screen on
[ "$(calls | grep -c '^up:radio0$')" = 1 ]

# Explicit DRM opt-out and old kernels cannot suppress the Wi-Fi wake event.
printf "config main main\n option drm_output_power 0\n" > "$base/config/e5-infoscreen"
sleep_at 1602; screen on; check sleeping false
printf "config main main\n option drm_output_power 1\n" > "$base/config/e5-infoscreen"
printf 0 > "$base/root/sys/class/display/dispc0/device/output_power_ready"
sleep_at 1903; screen on; check sleeping false

# Failed netifd up retains ownership, so the next screen-on can retry.
sleep_at 2204
ubus call fixture set '{"fail":"up"}' >/dev/null
screen on; check sleeping true; check error wake_failed
ubus call fixture set '{"fail":""}' >/dev/null
screen on; check sleeping false
check state idle

# Repeated concurrent screen-on notifications must produce one radio up.
sleep_at 2505
before=$(calls | grep -c '^up:radio0$')
pids=
for n in 1 2 3 4 5 6 7 8; do ucode "$base/output-power.uc" on & pids="$pids $!"; done
for pid in $pids; do wait "$pid"; done
sleep 1; check sleeping false
[ "$(calls | grep -c '^up:radio0$')" = "$((before+1))" ]

# A user's manual off remains authoritative, even if done while asleep.
sleep_at 2806
printf " option disabled 1\n" >> "$base/config/wireless"
before=$(calls | grep -c '^up:radio0$')
screen on; check sleeping false; check state off
[ "$(calls | grep -c '^up:radio0$')" = "$before" ]
screen on
[ "$(calls | grep -c '^up:radio0$')" = "$before" ]
grep -q preserved-password "$base/config/wireless"
kill "$daemon"; wait "$daemon"; daemon=
echo 'PASS real screen-on events: no evdev, off stays asleep, repeat/concurrent wakes, DRM opt-out, old kernel, failed-up retry and manual-off preservation'
