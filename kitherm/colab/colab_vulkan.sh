#!/usr/bin/env bash
# Give SPARTA a Vulkan driver for the NVIDIA GPU on a Colab (or other headless Linux) machine.
#
#   bash kitherm/colab/colab_vulkan.sh            (as root; the Colab notebook runs it)
#
# SPARTA reaches NVIDIA GPUs on Linux through Vulkan. Colab's GPU machines have the
# NVIDIA kernel driver and its CUDA libraries, but no Vulkan driver file (ICD), and
# the driver's GLX/Vulkan library needs X11/XCB, libdrm, libgbm and libglvnd, which a
# lean image may lack: the Vulkan loader then skips the driver without saying why.
# Its libraries must be the exact version of the loaded driver. Steps, each tried only
# if the one before did not give a usable GPU:
#   1. the Vulkan loader, vulkaninfo, and the libraries the driver's Vulkan part needs;
#      the driver's own folder (/usr/lib64-nvidia on Colab) in the linker's search list
#   2. an ICD file pointing at an NVIDIA EGL (then GLX) library already on the machine;
#      EGL first: Colab runs the driver with NVIDIA_DRIVER_CAPABILITIES=compute,utility,
#      where the GLX library cannot create a Vulkan instance (checked on a T4, driver
#      580.82.07: GLX "Could not get vkCreateInstance", EGL "Vulkan on Tesla T4")
#   3. Ubuntu's libnvidia-gl-<major>, only if its version is exactly the driver's
#   4. the GLX/EGL/Vulkan libraries extracted from NVIDIA's installer of that exact version
# Each check is SPARTA itself (sparta.gpu_available()); after a failed one, why():
# libraries the ICD's library cannot find, the Vulkan loader's own messages, the
# device nodes. Exit 0 when the GPU is usable, 1 when not (SPARTA then runs on the
# CPU), 2 without an NVIDIA GPU.
set -u
export DEBIAN_FRONTEND=noninteractive
ICD_DIR=/usr/share/vulkan/icd.d
LIBDIR=/usr/lib/x86_64-linux-gnu
DRIVER_DIRS="/usr/lib64-nvidia /usr/local/nvidia/lib64 /usr/lib/nvidia"
DEPS="libvulkan1 vulkan-tools libglvnd0 libx11-6 libx11-xcb1 libxcb1 libxcb-dri3-0 libxcb-present0 libxext6 libdrm2 libgbm1"

say() { echo "[vulkan] $*"; }

sparta_ok() {      # a fresh Python each time: the Vulkan loader reads the ICDs once per process
    python3 - <<'EOF'
import sys
try:
    import sparta
except ImportError as e:
    print("[vulkan] SPARTA not installed:", e); sys.exit(1)
ok = sparta.gpu_available()
print("[vulkan] SPARTA:", sparta.gpu_status())
sys.exit(0 if ok else 1)
EOF
}

icd_lib() {        # the library the current ICD file points at, resolved to a path
    local lib
    lib=$(sed -n 's/.*"library_path" *: *"\([^"]*\)".*/\1/p' "$ICD_DIR/nvidia_icd.json" 2>/dev/null)
    case "$lib" in
        /*) echo "$lib" ;;
        "") ;;
        *) ldconfig -p | awk -v l="$lib" '$1 == l {print $NF; exit}' ;;
    esac
}

why() {            # after a failed check: what keeps the loader from using the driver
    local lib miss
    lib=$(icd_lib)
    if [ -n "$lib" ] && [ -e "$lib" ]; then
        miss=$(ldd "$lib" 2>&1 | awk '/not found/ {print $1}' | tr '\n' ' ')
        say "  why: $lib needs: ${miss:-nothing missing}"
    else
        say "  why: the ICD's library ($(sed -n 's/.*"library_path" *: *"\([^"]*\)".*/\1/p' \
            "$ICD_DIR/nvidia_icd.json" 2>/dev/null)) is not found by the linker"
    fi
    if command -v vulkaninfo > /dev/null; then
        VK_LOADER_DEBUG=error,warn,driver vulkaninfo --summary 2>&1 \
            | grep -iE "error|fail|cannot|unable|deviceName|driverName|GPU id" | grep -v "^ *$" \
            | awk '!seen[$0]++' | head -12 | sed 's/^/[vulkan]   loader: /'
    fi
    local devs="" f
    for f in /dev/nvidia* /dev/dri; do [ -e "$f" ] && devs="$devs $f"; done
    say "  why: devices:${devs:- none}; NVIDIA_DRIVER_CAPABILITIES=${NVIDIA_DRIVER_CAPABILITIES:-unset}"
}

write_icd() {      # $1: library (name or path) that holds the NVIDIA Vulkan ICD
    mkdir -p "$ICD_DIR"
    cat > "$ICD_DIR/nvidia_icd.json" <<EOF
{
    "file_format_version" : "1.0.1",
    "ICD": {
        "library_path": "$1",
        "api_version" : "1.3"
    }
}
EOF
    say "ICD -> $1"
}

try_icd() {        # $1: library; write the ICD, check, explain a failure
    write_icd "$1"
    if sparta_ok; then exit 0; fi
    why
}

# Colab keeps nvidia-smi and the driver's libraries off the default PATH on some images
export PATH="$PATH:/opt/bin:/usr/local/nvidia/bin:/usr/lib64-nvidia/bin"
if ! command -v nvidia-smi > /dev/null || ! nvidia-smi > /dev/null 2>&1; then
    if ls /dev/nvidia[0-9]* > /dev/null 2>&1; then
        say "a GPU device is there, but nvidia-smi is missing or fails; SPARTA will use the CPU"
        exit 1
    fi
    say "no NVIDIA GPU on this machine (no /dev/nvidia*): Runtime > Disconnect and delete runtime, then Connect,"
    say "starts one with the notebook's GPU setting; SPARTA will use the CPU"
    exit 2
fi
DRV=$(nvidia-smi --query-gpu=driver_version --format=csv,noheader | head -1 | tr -d ' ')
GPU=$(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader | head -1)
MAJ=${DRV%%.*}
say "GPU $GPU, driver $DRV"

# 1. loader, the libraries the driver's Vulkan part needs, the driver's folder for the linker
apt-get -qq update > /dev/null 2>&1
# shellcheck disable=SC2086
if ! apt-get -qq install -y --no-install-recommends $DEPS > /dev/null 2>&1; then
    say "apt could not install all of: $DEPS"
fi
for d in $DRIVER_DIRS; do
    if [ -d "$d" ] && ! grep -qxF "$d" /etc/ld.so.conf.d/*.conf 2>/dev/null; then
        echo "$d" > "/etc/ld.so.conf.d/zz-kitherm-$(basename "$d").conf"
        say "linker: added $d"
    fi
done
ldconfig
if sparta_ok; then exit 0; fi

# 2. a library already on the machine: EGL first (works headless), then GLX (NVIDIA's usual ICD)
for lib in libEGL_nvidia libGLX_nvidia; do
    for d in $DRIVER_DIRS "$LIBDIR"; do
        for f in "$d/$lib.so.0" "$d/$lib.so.$DRV"; do
            if [ -e "$f" ]; then
                try_icd "$f"
                continue 3
            fi
        done
    done
done

# 3. Ubuntu's package, only at exactly the driver's version
CAND=$(apt-cache policy "libnvidia-gl-$MAJ" 2>/dev/null | awk '/Candidate:/ {print $2}')
if [ -n "$CAND" ] && [ "${CAND%%-*}" = "$DRV" ]; then
    say "installing libnvidia-gl-$MAJ $CAND"
    if apt-get -qq install -y --no-install-recommends "libnvidia-gl-$MAJ=$CAND" > /dev/null 2>&1; then
        try_icd libGLX_nvidia.so.0
    fi
else
    say "libnvidia-gl-$MAJ: candidate '${CAND:-none}' is not driver $DRV; skipped"
fi

# 4. NVIDIA's installer of the same version: extract, copy the GLX/EGL/Vulkan libraries only
TMP=$(mktemp -d)
RUN="NVIDIA-Linux-x86_64-$DRV.run"
for url in "https://us.download.nvidia.com/tesla/$DRV/$RUN" \
           "https://us.download.nvidia.com/XFree86/Linux-x86_64/$DRV/$RUN"; do
    say "downloading $url"
    if curl -fsSL -o "$TMP/$RUN" "$url"; then break; fi
    rm -f "$TMP/$RUN"
done
if [ -s "$TMP/$RUN" ]; then
    sh "$TMP/$RUN" --extract-only --target "$TMP/nv" > /dev/null 2>&1
    n=0
    for pat in libGLX_nvidia libEGL_nvidia libnvidia-glcore libnvidia-eglcore libnvidia-glsi libnvidia-glvkspirv \
               libnvidia-gpucomp libnvidia-tls libnvidia-rtcore libnvidia-allocator; do
        f="$TMP/nv/$pat.so.$DRV"
        [ -e "$f" ] || continue
        [ -e "$LIBDIR/$pat.so.$DRV" ] || cp "$f" "$LIBDIR/"
        n=$((n + 1))
    done
    ln -sf "libGLX_nvidia.so.$DRV" "$LIBDIR/libGLX_nvidia.so.0"
    [ -e "$LIBDIR/libEGL_nvidia.so.$DRV" ] && ln -sf "libEGL_nvidia.so.$DRV" "$LIBDIR/libEGL_nvidia.so.0"
    ldconfig
    say "copied $n libraries of driver $DRV"
    rm -rf "$TMP"
    [ -e "$LIBDIR/libEGL_nvidia.so.0" ] && try_icd "$LIBDIR/libEGL_nvidia.so.0"
    try_icd "$LIBDIR/libGLX_nvidia.so.0"
else
    say "could not download NVIDIA's installer for driver $DRV"
fi
say "no usable Vulkan GPU: SPARTA will run on the CPU (double precision; same results, slower)"
exit 1
