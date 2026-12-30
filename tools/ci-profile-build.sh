#!/bin/bash
# Hosted build steps. Run through tools/build-release.py for logs and locking.
set -euo pipefail
top=$(cd "$(dirname "$0")/.." && pwd)
cd "$top"
step=${1:?baseline, base, boot-tools or kernel}
workspace=${2:?absolute CI workspace}
profile=${3:-}
source="$workspace/sources/e5-kernel"
jobs=${JOBS:-4}

case "$step" in
    baseline)
        python3 tools/build-profile-kernel.py --workspace "$workspace" --profile e5 --jobs "$jobs"
        M8_CONFIG_ONLY=1 M8_KERNEL="$source" M8_BUILD="$workspace/objects/m8-config" \
            M8_OUT="$workspace/kernels/m8" bash devices/m8/build-probe.sh
        ;;
    base)
        archive="$workspace/e5-ci-inputs.tar.gz"
        curl --fail --location --retry 5 --proto '=https' --proto-redir '=https' \
            -o "$archive" https://github.com/sprd-linux-devs/e5-linux/releases/download/build-inputs/e5-ci-inputs.tar.gz
        python3 tools/ci-inputs.py restore "$archive" \
            --sha256 b9a67fecd5393da8fae58457d841a73105e664af19b5355f3c71d922400536d6
        bash openwrt/build-modemmanager.sh
        bash openwrt/build-bluez.sh
        sh openwrt/build-screen-wayland.sh
        python3 devices/common/build-screen-native.py
        python3 tools/build-ufs-id.py
        E5_INFOSCREEN="$top/ci/infoscreen" E5_INFOSCREEN_PLUGINS="$top/ci/infoscreen-plugins" \
            E5_STANDALONE=1 E5_DEVICE_FILES=0 E5_ROOT_MODULES_ONLY=1 E5_ROOTFS_TAR_ONLY=1 \
            E5_ROOT_MODULES="$workspace/kernels/e5/root-modules.tar" \
            UNISOC_LPAC_APKS="$workspace/artifacts/lpac" UNISOC_UHTTPD_APKS="$workspace/artifacts/uhttpd" \
            bash openwrt/build-rootfs.sh
        mkdir -p "$workspace/base/e5"
        tar -xzf work/openwrt/e5-openwrt-25.12.5-generic-rootfs.tar.gz -C "$workspace/base/e5"
        test -f "$workspace/base/e5/usr/share/e5-infoscreen/default.config"
        tar -cf "$workspace/base/defaults.tar" -C "$workspace/base/e5" etc/config etc/hosts
        ;;
    boot-tools)
        toolroot=$(mktemp -d "${TMPDIR:?runner supplies owned temporary storage}/e5-f2fs-tools.XXXXXX")
        names=$(python3 -c 'import runpy, sys; print("\n".join(runpy.run_path(sys.argv[1])["FILES"]))' \
            "$top/boot/prepare-f2fs-tools.py")
        readarray -t files <<< "$names"
        docker run --rm --platform linux/arm64 \
            -v "$toolroot:/boot-input" --entrypoint /bin/sh e5-openwrt-base:25.12.5 -ec '
                for attempt in 1 2 3; do
                    if apk update && apk add --no-scripts f2fs-tools resize2fs ucode-mod-fs; then break; fi
                    [ "$attempt" -lt 3 ] || exit 1
                    sleep 3
                done
                for name do
                    source=/$name
                    [ -f "$source" ] || source=/usr/$name
                    mkdir -p "/boot-input/${name%/*}"
                    cp -L "$source" "/boot-input/$name"
                done
            ' boot-tools "${files[@]}"
        python3 "$top/boot/prepare-f2fs-tools.py" --root "$toolroot" --out "$workspace/artifacts/f2fs-tools"
        ;;
    kernel)
        case "$profile" in
            e5) python3 upstream/check-container-support.py "$workspace/kernels/e5" ;;
            k1|yuanhang41s)
                python3 "devices/$profile/build-kernel.py" --kernel "$source" \
                    --build "$workspace/objects/$profile" --base-config "$workspace/kernels/m8/config" \
                    --out "$workspace/kernels/$profile" --jobs "$jobs"
                ;;
            *) python3 tools/build-profile-kernel.py --workspace "$workspace" --profile "$profile" --jobs "$jobs" ;;
        esac
        ;;
    *) echo "Unknown hosted build step: $step" >&2; exit 2 ;;
esac
