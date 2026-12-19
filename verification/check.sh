#!/bin/bash
set -euo pipefail
VERIFY_DIR=$(pwd)
python3 ./extract-uki.py
python3 - <<'PY'
from pathlib import Path
args=Path('cmdline').read_bytes().rstrip(b'\0').decode().split()
assert 'module.sig_enforce=1' in args, 'Signature enforcement missing'
assert not any(a.startswith('talos.experimental.wipe=') for a in args), 'Default boot profile would wipe disks'
print('Default boot profile enforces module signatures and has no wipe argument')
PY
bash ./extract-ikconfig ./linux > ./kernel.config
grep -Fx CONFIG_CEPH_FS=y ./kernel.config
grep -Fx CONFIG_CEPH_LIB=y ./kernel.config
grep -Fx CONFIG_DRM_I915=m ./kernel.config
grep -Fx CONFIG_INTEL_MEI=m ./kernel.config
grep -Fx CONFIG_INTEL_MEI_ME=m ./kernel.config
grep -Fx CONFIG_INTEL_MEI_GSC=m ./kernel.config
grep -Fx CONFIG_INTEL_MEI_PXP=m ./kernel.config
grep -Fx CONFIG_MODULE_SIG_ALL=y ./kernel.config
mkdir -p ./initramfs
cd "$VERIFY_DIR/initramfs"
zstd -dc ../initrd | cpio -id --quiet
unsquashfs -d "$VERIFY_DIR/rootfs" rootfs.sqsh >"$VERIFY_DIR/unsquashfs.log"
cd "$VERIFY_DIR"
release=${KERNEL_RELEASE:?Set KERNEL_RELEASE from the build versions.env}
test -d "rootfs/usr/lib/modules/$release"
i915="rootfs/usr/lib/modules/$release/kernel/drivers/gpu/drm/i915/i915.ko"
test -s "$i915"
modinfo -F vermagic "$i915" | grep -F "$release"
test -n "$(modinfo -F signer "$i915")"
grep -F 'kernel/fs/ceph/ceph.ko' "rootfs/usr/lib/modules/$release/modules.builtin"
grep -F 'kernel/net/ceph/libceph.ko' "rootfs/usr/lib/modules/$release/modules.builtin"
test -n "$(find rootfs/usr/lib/firmware/i915 -type f -print -quit)"
modprobe -d ./rootfs/usr -S "$release" --show-depends i915
# The MEI modules must come from the same kernel build as i915: built for this
# release and signed with the same key. mei-gsc needs mei-me, and mei-me and
# mei_pxp need mei.
i915_key=$(modinfo -F sig_key "$i915")
test -n "$i915_key"
for path in mei.ko mei-me.ko mei-gsc.ko pxp/mei_pxp.ko; do
  name=${path##*/}
  module="rootfs/usr/lib/modules/$release/kernel/drivers/misc/mei/$path"
  if [ ! -s "$module" ]; then
    echo "$name is missing from the root filesystem" >&2
    exit 1
  fi
  if ! modinfo -F vermagic "$module" | grep -F "$release"; then
    echo "$name was not built for $release" >&2
    exit 1
  fi
  if [ -z "$(modinfo -F signer "$module")" ]; then
    echo "$name is not signed" >&2
    exit 1
  fi
  if [ "$(modinfo -F sig_key "$module")" != "$i915_key" ]; then
    echo "$name is not signed with the key that signed i915.ko" >&2
    exit 1
  fi
done
echo "mei, mei-me, mei-gsc and mei_pxp are signed with the same key as i915"
modprobe -d ./rootfs/usr -S "$release" --show-depends mei-gsc
modprobe -d ./rootfs/usr -S "$release" --show-depends mei_pxp
# Talos itself must look for modules under this kernel release, not the stock one.
if ! grep -qaF "/usr/lib/modules/$release/modules.builtin" rootfs/usr/bin/init; then
  echo "Talos does not look for kernel modules in /usr/lib/modules/$release" >&2
  exit 1
fi
echo "Talos looks for kernel modules in /usr/lib/modules/$release"
python3 - <<'PY'
from pathlib import Path
mods=list(Path('rootfs/usr/lib/modules').rglob('*.ko'))
unsigned=[str(p) for p in mods if not p.read_bytes().endswith(b'~Module signature appended~\n')]
assert not unsigned,unsigned
print(f'All {len(mods)} packaged modules have appended signatures')
PY
printf 'INSTALLER_CONTENTS_VERIFIED\n'
