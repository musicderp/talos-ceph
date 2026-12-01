import io
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "verification"))
from boot_assets import ESP_TYPE, SECTOR, check_cmdline, esp_offset, grub_default_cmdline, uki_sections

DEFAULT = "talos.platform=metal console=tty0 module.sig_enforce=1"


def uki(sections):
    """Build a minimal PE image holding the given {name: bytes} sections."""
    pe, optional = 0x40, 16
    table = pe + 24 + optional
    offset = table + 40 * len(sections)
    data = bytearray(b"MZ".ljust(0x3C, b"\0") + struct.pack("<I", pe))
    data += b"PE\0\0" + struct.pack("<HH", 0x8664, len(sections)) + bytes(12) + struct.pack("<HH", optional, 0)
    data += bytes(optional)
    body = b""
    for name, content in sections.items():
        padded = content + bytes(-len(content) % 16)
        data += name.encode().ljust(8, b"\0") + struct.pack("<IIII", len(content), 0, len(padded), offset + len(body)) + bytes(16)
        body += padded
    return bytes(data + body)


def gpt_disk(types, first_lba=2048):
    disk = bytearray(SECTOR * 40)
    header = bytearray(92)
    header[:8] = b"EFI PART"
    struct.pack_into("<Q", header, 72, 2)
    struct.pack_into("<II", header, 80, len(types), 128)
    disk[SECTOR:SECTOR + 92] = header
    for index, kind in enumerate(types):
        entry = bytearray(128)
        entry[:16] = kind
        struct.pack_into("<QQ", entry, 32, first_lba + 1000 * index, first_lba + 1000 * index + 999)
        disk[2 * SECTOR + 128 * index:2 * SECTOR + 128 * (index + 1)] = entry
    return io.BytesIO(disk)


class UnifiedKernelImage(unittest.TestCase):
    def test_sections_are_returned_without_padding(self):
        sections = uki_sections(uki({".linux": b"kernel", ".initrd": b"initramfs!", ".cmdline": DEFAULT.encode()}))
        self.assertEqual(sections[".linux"], b"kernel")
        self.assertEqual(sections[".initrd"], b"initramfs!")
        self.assertEqual(sections[".cmdline"].decode(), DEFAULT)

    def test_non_pe_and_truncated_images_are_rejected(self):
        with self.assertRaises(ValueError):
            uki_sections(b"not a kernel")
        with self.assertRaises(ValueError):
            uki_sections(uki({".linux": b"kernel" * 100})[:-64])


class EfiPartition(unittest.TestCase):
    def test_gpt_partition_is_found_by_type(self):
        other = bytes(range(16))
        self.assertEqual(esp_offset(gpt_disk([other, ESP_TYPE])), 3048 * SECTOR)

    def test_mbr_partition_is_found_without_gpt(self):
        disk = bytearray(SECTOR * 4)
        disk[446 + 16 + 4] = 0xEF
        struct.pack_into("<I", disk, 446 + 16 + 8, 4096)
        disk[510:512] = b"\x55\xaa"
        self.assertEqual(esp_offset(io.BytesIO(disk)), 4096 * SECTOR)

    def test_image_without_efi_partition(self):
        self.assertIsNone(esp_offset(gpt_disk([bytes(range(16))])))
        self.assertIsNone(esp_offset(io.BytesIO(bytes(SECTOR * 4))))


class CommandLine(unittest.TestCase):
    def test_default_arguments_pass(self):
        check_cmdline(DEFAULT, "test")

    def test_missing_signature_enforcement_fails(self):
        with self.assertRaisesRegex(ValueError, "signature enforcement"):
            check_cmdline("talos.platform=metal module.sig_enforce=0", "test")

    def test_wipe_argument_fails(self):
        with self.assertRaisesRegex(ValueError, "wipe"):
            check_cmdline(DEFAULT + " talos.experimental.wipe=system", "test")

    def test_grub_default_entry_excludes_the_reset_entry(self):
        config = ('set default=0\nmenuentry "Talos ISO" {\n\tlinux /boot/vmlinuz ' + DEFAULT + "\n\tinitrd /boot/initramfs.xz\n}\n"
                  'menuentry "Reset Talos installation" {\n\tlinux /boot/vmlinuz ' + DEFAULT + " talos.experimental.wipe=system\n}\n")
        self.assertEqual(grub_default_cmdline(config), DEFAULT)
        check_cmdline(grub_default_cmdline(config), "test")
        with self.assertRaises(ValueError):
            grub_default_cmdline("set default=0\n")


if __name__ == "__main__":
    unittest.main()
