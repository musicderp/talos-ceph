#!/usr/bin/env python3
"""Apply narrow, checked customizations to the pinned upstream sources."""
from pathlib import Path
import sys

from ceph_patch import prepare as prepare_ceph
from talos_tools import prepare as prepare_tools

root = Path(__file__).resolve().parents[1]
versions = dict(line.split("=", 1) for line in (root / "versions.env").read_text().splitlines() if line and not line.startswith("#"))
kind = sys.argv[1]
source = Path(sys.argv[2])

# Intel MEI modules shipped in the Talos root filesystem, for HuC on Arc
# A-series (DG2) cards: there i915 loads HuC through the card's GSC, which it
# reaches through mei-gsc and mei_pxp. mei-gsc.ko needs symbols from mei-me.ko,
# and all of them need mei.ko; Talos fails its build when a packaged module has
# an unresolved symbol, so the dependencies go in with them.
MEI_MODULES = tuple(f"kernel/drivers/misc/mei/{name}.ko" for name in ("mei", "mei-me", "mei-gsc", "pxp/mei_pxp"))
MEI_SETTINGS = ("CONFIG_INTEL_MEI=m", "CONFIG_INTEL_MEI_ME=m", "CONFIG_INTEL_MEI_GSC=m", "CONFIG_INTEL_MEI_PXP=m")

# Talos fails its build on any output from depmod. mei-gsc.ko declares each of
# its three auxiliary-bus aliases twice in the kernel source (in its device
# table and again with MODULE_ALIAS), and depmod warns about each duplicate.
# The duplicates are harmless: both entries name the same module. Exactly these
# warnings are dropped; any other depmod output still fails the build.
DEPMOD_CHECK = "DEPMOD_OUTPUT=$(depmod -b /build/usr -F /staging/System.map --errsyms -w ${KERNEL_VERSION} 2>&1)\n"
DEPMOD_ANCHOR = (
    "xargs -a modules-amd64.txt -I {} install -D usr/lib/modules/${KERNEL_VERSION}/{} /build/usr/lib/modules/${KERNEL_VERSION}/{}\n"
    "\n"
    "# check if the output of the command is empty, as depmod doesn't fail and just prints a warning\n"
    + DEPMOD_CHECK
)
DEPMOD_KNOWN_DUPLICATES = r"""
# talos-ceph: mei-gsc.ko declares each of its auxiliary-bus aliases twice in the
# kernel source, so depmod reports them as duplicates. Ignore exactly those
# warnings; anything else is still a failure.
DEPMOD_UNEXPECTED=""
while IFS= read -r line; do
    case "${line}" in
        "") ;;
        "depmod: WARNING: duplicate module alias:") ;;
        "auxiliary:i915.mei_gsc mei_gsc") ;;
        "auxiliary:i915.mei_gscfi mei_gsc") ;;
        "auxiliary:xe.mei_gscfi mei_gsc") ;;
        *) DEPMOD_UNEXPECTED="${DEPMOD_UNEXPECTED}${line}" ;;
    esac
done <<< "${DEPMOD_OUTPUT}"
if [ -n "${DEPMOD_OUTPUT}" ] && [ -z "${DEPMOD_UNEXPECTED}" ]; then
    echo "depmod reported only the known duplicate mei_gsc aliases, which are ignored:"
    echo "${DEPMOD_OUTPUT}"
    DEPMOD_OUTPUT=""
fi
"""

def replace_once(path, before, after):
    text = path.read_text()
    if text.count(before) != 1:
        raise SystemExit(f"Expected exactly one matching source block in {path}")
    path.write_text(text.replace(before, after))

if kind == "kernel":
    config = source / "kernel/build/config-amd64"
    for setting in ("CONFIG_CEPH_FS=y", "CONFIG_CEPH_LIB=y", "CONFIG_DRM_I915=m", "CONFIG_MODULE_SIG_ALL=y") + MEI_SETTINGS:
        assert setting in config.read_text().splitlines(), setting
    prepare_ceph(source, versions)
    replace_once(config, 'CONFIG_LOCALVERSION="-talos"', 'CONFIG_LOCALVERSION="-talos-ceph1"')
elif kind == "talos":
    modules = source / "hack/modules-amd64.txt"
    entries = set(modules.read_text().splitlines())
    entries.add("kernel/drivers/gpu/drm/i915/i915.ko")
    entries.update(MEI_MODULES)
    modules.write_text("\n".join(sorted(entries)) + "\n")
    dockerfile = source / "Dockerfile"
    marker = "COPY --link --from=modules-amd64 /usr/lib/modules /rootfs/usr/lib/modules"
    replace_once(dockerfile, marker, marker + "\nCOPY --link --from=pkg-linux-firmware /usr/lib/firmware/i915 /rootfs/usr/lib/firmware/i915")
    replace_once(dockerfile, DEPMOD_ANCHOR, DEPMOD_ANCHOR + DEPMOD_KNOWN_DUPLICATES)
    # Associate published images with this build repository, not the upstream repo.
    dockerfile.write_text(dockerfile.read_text().replace(
        "org.opencontainers.image.source=https://github.com/siderolabs/talos",
        "org.opencontainers.image.source=https://github.com/musicderp/talos-ceph"))
    prepare_tools(source)
    # Talos resolves /usr/lib/modules/<release> from this constant, both for
    # on-demand module loading and for its built-in module list.
    replace_once(source / "pkg/machinery/constants/constants.go",
                 f'DefaultKernelVersion = "{versions["KERNEL_VERSION"]}-talos"',
                 f'DefaultKernelVersion = "{versions["KERNEL_RELEASE"]}"')
else:
    raise SystemExit("Usage: prepare.py kernel|talos SOURCE")
print(f"Prepared {kind}: {source}")
