#!/bin/sh
# Read-only Y60 screen diagnostics. No service restart, modeset or register access.
echo '=== identity ==='
uname -a
cat /etc/e5/device-profile /etc/e5/release.json 2>/dev/null
echo '=== display services ==='
ubus call service list '{"name":"e5-infoscreen","verbose":true}' 2>/dev/null
ps -o pid,ppid,stat,comm | grep -E 'PID|cage|cog|WPE|seatd|screen-power|uhttpd'
echo '=== DRM connectors ==='
ls -l /dev/dri 2>/dev/null
for node in /sys/class/drm/card*-*; do
    [ -d "$node" ] || continue
    echo "$node"
    for prop in status enabled modes; do
        [ ! -r "$node/$prop" ] || { echo "$prop:"; cat "$node/$prop"; }
    done
done
echo '=== output/backlight state ==='
cat /tmp/run/e5-infoscreen/display /sys/class/display/dispc0/device/output_power_ready 2>/dev/null
for node in /sys/class/backlight/*; do
    [ -d "$node" ] || continue
    echo "$node"
    for prop in brightness actual_brightness bl_power max_brightness; do
        [ ! -r "$node/$prop" ] || { echo "$prop:"; cat "$node/$prop"; }
    done
done
for option in enabled brightness drm_output_power ui_scale; do
    printf '%s=' "$option"; uci -q get "e5-infoscreen.main.$option"
done
echo '=== package versions ==='
apk info -v cage cog libcogcore libwpewebkit libxkbcommon libwlroots 2>/dev/null
echo '=== display log ==='
logread | grep -Ei 'e5-infoscreen|cage|cog|WebKit|WPE|seatd|libseat|screen-output|screen-power|xkb|EGL|GBM|DRM|segfault|trap|oom-kill|out of memory' | tail -180
echo '=== display kernel log ==='
dmesg | grep -Ei 'sprd.*(dpu|dsi|dphy|panel|disp|drm)|drm|ILI9488|lcd_name|lcd_id|probe.*fail|render|GPU|segfault|trap' | tail -160
echo '=== local page response ==='
wget -S -O /dev/null -T 5 http://127.0.0.1:8088/ 2>&1
