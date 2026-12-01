#!/usr/bin/env python3
"""Check the published ISO and PXE boot files against the verified installer.

Run after check.sh, from the directory holding the `linux` and `initrd` it
extracted from the installer's boot image. Every boot path in the published
files must carry exactly that kernel and initramfs, and must boot by default
with module signature enforcement and without a wipe argument.
"""
import hashlib
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

SECTOR = 512
ESP_TYPE = bytes.fromhex("28732ac11ff8d211ba4b00a0c93ec93b")  # C12A7328-F81F-11D2-BA4B-00A0C93EC93B


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def file_sha256(path):
    with open(path, "rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def uki_sections(data):
    """Return the named PE sections of a unified kernel image."""
    if data[:2] != b"MZ":
        raise ValueError("Not a PE image")
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe:pe + 4] != b"PE\0\0":
        raise ValueError("PE signature missing")
    count = struct.unpack_from("<H", data, pe + 6)[0]
    table = pe + 24 + struct.unpack_from("<H", data, pe + 20)[0]
    sections = {}
    for index in range(count):
        entry = table + 40 * index
        name = data[entry:entry + 8].rstrip(b"\0").decode()
        virtual_size = struct.unpack_from("<I", data, entry + 8)[0]
        size, offset = struct.unpack_from("<II", data, entry + 16)
        size = min(size, virtual_size) if virtual_size else size
        if offset + size > len(data):
            raise ValueError("PE section extends past the end of the image")
        sections.setdefault(name, data[offset:offset + size])
    return sections


def esp_offset(image):
    """Return the byte offset of the EFI system partition in a disk image, or None."""
    image.seek(SECTOR)
    header = image.read(92)
    if header[:8] == b"EFI PART":
        entries_lba, = struct.unpack_from("<Q", header, 72)
        count, entry_size = struct.unpack_from("<II", header, 80)
        if count > 1024 or entry_size < 128:
            raise ValueError("Implausible GPT partition table")
        image.seek(entries_lba * SECTOR)
        table = image.read(count * entry_size)
        for index in range(count):
            entry = table[index * entry_size:(index + 1) * entry_size]
            if entry[:16] == ESP_TYPE:
                return struct.unpack_from("<Q", entry, 32)[0] * SECTOR
    image.seek(446)
    mbr = image.read(66)
    if mbr[64:] == b"\x55\xaa":
        for index in range(4):
            entry = mbr[index * 16:(index + 1) * 16]
            if entry[4] == 0xEF:
                return struct.unpack_from("<I", entry, 8)[0] * SECTOR
    return None


def check_cmdline(cmdline, what):
    args = cmdline.split()
    if "module.sig_enforce=1" not in args:
        raise ValueError(f"{what}: module signature enforcement missing")
    if any(arg.startswith("talos.experimental.wipe=") for arg in args):
        raise ValueError(f"{what}: default boot would wipe disks")


def grub_default_cmdline(config):
    """Return the kernel arguments of the first GRUB menu entry."""
    for line in config.splitlines():
        words = line.split()
        if words[:1] == ["linux"]:
            return " ".join(words[2:])
    raise ValueError("No linux entry in the ISO GRUB configuration")


def run(*command):
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        raise SystemExit(f"{command[0]} failed:\n{result.stdout}{result.stderr}")


def main(assets):
    assets = Path(assets)
    verified = {"kernel": file_sha256("linux"), "initramfs": file_sha256("initrd")}

    def same(digest, kind, what):
        if digest != verified[kind]:
            raise SystemExit(f"{what} differs from the verified installer {kind}")

    same(file_sha256(assets / "vmlinuz-amd64"), "kernel", "PXE kernel")
    same(file_sha256(assets / "initramfs-amd64.xz"), "initramfs", "PXE initramfs")
    check_cmdline((assets / "cmdline-metal-amd64").read_text(), "PXE command line")
    print("PXE kernel and initramfs are identical to the verified installer boot image")

    iso = assets / "metal-amd64.iso"
    paths = []
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temporary:
        root = Path(temporary) / "iso"
        run("xorriso", "-osirrox", "on", "-indev", str(iso), "-extract", "/", str(root))
        if (root / "boot/vmlinuz").exists():
            same(file_sha256(root / "boot/vmlinuz"), "kernel", "ISO GRUB kernel")
            same(file_sha256(root / "boot/initramfs.xz"), "initramfs", "ISO GRUB initramfs")
            check_cmdline(grub_default_cmdline((root / "boot/grub/grub.cfg").read_text()), "ISO GRUB default entry")
            paths.append("BIOS GRUB")
        with iso.open("rb") as image:
            offset = esp_offset(image)
        if offset is not None:
            esp = Path(temporary) / "esp"
            esp.mkdir()
            run("mcopy", "-s", "-n", "-i", f"{iso}@@{offset}", "::EFI/Linux", str(esp))
            ukis = sorted(path for path in esp.rglob("*") if path.suffix.lower() == ".efi")
            if not ukis:
                raise SystemExit("ISO EFI partition has no unified kernel image")
            for uki in ukis:
                sections = uki_sections(uki.read_bytes())
                same(sha256(sections[".linux"]), "kernel", f"ISO {uki.name} kernel")
                same(sha256(sections[".initrd"]), "initramfs", f"ISO {uki.name} initramfs")
                check_cmdline(sections[".cmdline"].rstrip(b"\0").decode(), f"ISO {uki.name}")
            paths.append("UEFI " + ", ".join(uki.name for uki in ukis))
    if not paths:
        raise SystemExit("No boot path found in the ISO")
    print("ISO boot paths carry the verified kernel and initramfs: " + "; ".join(paths))
    print("BOOT_ASSETS_VERIFIED")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: boot_assets.py ASSET_DIR")
    try:
        main(sys.argv[1])
    except ValueError as error:
        raise SystemExit(str(error))
