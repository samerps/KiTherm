#!/usr/bin/env bash
# Give SPARTA a Vulkan driver for the NVIDIA GPU on a Colab (or other headless Linux) machine.
#
#   bash kitherm/colab/colab_vulkan.sh            (as root; the Colab notebook runs it)
#
# SPARTA reaches NVIDIA GPUs on Linux through Vulkan. Colab's GPU machines have the
# NVIDIA kernel driver and its CUDA libraries, but usually not the driver's Vulkan
# part. Its libraries must be the exact version of the loaded driver. Steps, each
# tried only if the one before did not give a usable GPU:
#   1. the Vulkan loader (libvulkan1) and vulkaninfo
#   2. an ICD file pointing at an NVIDIA GLX/Vulkan library already on the machine
#      (Colab mounts the driver's libraries in /usr/lib64-nvidia)
#   3. Ubuntu's libnvidia-gl-<major>, only if its version is exactly the driver's
#   4. the libraries extracted from NVIDIA's own installer of that exact version
# The result is checked with SPARTA itself (sparta.gpu_available()). Exit 0 when
# the GPU is usable, 1 when not (SPARTA then runs on the CPU), 2 without an NVIDIA GPU.
set -u
export DEBIAN_FRONTEND=noninteractive
ICD_DIR=/usr/share/vulkan/icd.d
LIBDIR=/usr/lib/x86_64-linux-gnu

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

# 1. loader
apt-get -qq update > /dev/null 2>&1
apt-get -qq install -y libvulkan1 vulkan-tools > /dev/null 2>&1 || say "apt could not install libvulkan1"
if sparta_ok; then exit 0; fi

# 2. a library already on the machine
for d in /usr/lib64-nvidia "$LIBDIR" /usr/lib/nvidia /usr/local/nvidia/lib64; do
    for f in "$d"/libGLX_nvidia.so.0 "$d"/libGLX_nvidia.so."$DRV"; do
        if [ -e "$f" ]; then
            write_icd "$f"
            if sparta_ok; then exit 0; fi
        fi
    done
done

# 3. Ubuntu's package, only at exactly the driver's version
CAND=$(apt-cache policy "libnvidia-gl-$MAJ" 2>/dev/null | awk '/Candidate:/ {print $2}')
if [ -n "$CAND" ] && [ "${CAND%%-*}" = "$DRV" ]; then
    say "installing libnvidia-gl-$MAJ $CAND"
    apt-get -qq install -y --no-install-recommends "libnvidia-gl-$MAJ=$CAND" > /dev/null 2>&1 \
        && { [ -e "$ICD_DIR/nvidia_icd.json" ] || write_icd libGLX_nvidia.so.0; } \
        && sparta_ok && exit 0
else
    say "libnvidia-gl-$MAJ: candidate '${CAND:-none}' is not driver $DRV; skipped"
fi

# 4. NVIDIA's installer of the same version: extract, copy the GLX/Vulkan libraries only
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
    for pat in libGLX_nvidia libnvidia-glcore libnvidia-glvkspirv libnvidia-gpucomp libnvidia-tls \
               libnvidia-rtcore libnvidia-allocator; do
        f="$TMP/nv/$pat.so.$DRV"
        [ -e "$f" ] || continue
        [ -e "$LIBDIR/$pat.so.$DRV" ] || cp "$f" "$LIBDIR/"
        n=$((n + 1))
    done
    ln -sf "libGLX_nvidia.so.$DRV" "$LIBDIR/libGLX_nvidia.so.0"
    ldconfig
    say "copied $n libraries of driver $DRV"
    write_icd libGLX_nvidia.so.0
    rm -rf "$TMP"
    if sparta_ok; then exit 0; fi
else
    say "could not download NVIDIA's installer for driver $DRV"
fi
command -v vulkaninfo > /dev/null && vulkaninfo --summary 2>&1 | tail -15
say "no usable Vulkan GPU: SPARTA will run on the CPU (double precision; same results, slower)"
exit 1
