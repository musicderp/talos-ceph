from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from talos_tools import FIXED, FIXED_SUMS, TOOL, drop_deleted_module

OLD = "v0.0.0-20260708185140-0c30eb543ad8"


def go_mod(pin=OLD, ons=True, ons_suffix=" // indirect"):
    lines = ["module github.com/siderolabs/talos/tools", "", "go 1.26.5", "", "tool (", f"\t{TOOL}", ")", "",
             "require (", "\tgithub.com/MirrexOne/unqueryvet v1.5.4 // indirect"]
    if ons:
        lines += [f"\tgithub.com/ONSdigital/dp-api-clients-go/v2 v2.282.0{ons_suffix}",
                  "\tgithub.com/ONSdigital/dp-net/v3 v3.11.0 // indirect",
                  "\tgithub.com/ONSdigital/log.go/v2 v2.5.2 // indirect"]
    lines += ["\tgithub.com/OneOfOne/xxhash v1.2.8 // indirect", f"\t{TOOL} {pin} // indirect", ")"]
    return "\n".join(lines) + "\n"


def go_sum(pin=OLD, ons=True):
    lines = ["github.com/MirrexOne/unqueryvet v1.5.4 h1:aaa=", "github.com/MirrexOne/unqueryvet v1.5.4/go.mod h1:bbb="]
    if ons:
        lines += ["github.com/ONSdigital/dp-api-clients-go/v2 v2.282.0 h1:ccc=",
                  "github.com/ONSdigital/dp-api-clients-go/v2 v2.282.0/go.mod h1:ddd=",
                  "github.com/ONSdigital/log.go/v2 v2.5.2/go.mod h1:eee="]
    lines += [f"{TOOL} {pin} h1:fff=", f"{TOOL} {pin}/go.mod h1:ggg=", "github.com/shopspring/decimal v1.6.0 h1:hhh="]
    return "\n".join(lines) + "\n"


class DeletedModule(unittest.TestCase):
    def test_broken_release_is_fixed(self):
        state, mod, sums = drop_deleted_module(go_mod(), go_sum())
        self.assertEqual(state, "apply")
        self.assertEqual(mod, go_mod(pin=FIXED, ons=False))
        self.assertNotIn("ONSdigital", sums)
        self.assertNotIn(OLD, sums)
        for line in FIXED_SUMS:
            self.assertEqual(sums.splitlines().count(line), 1)
        self.assertEqual(len(sums.splitlines()), len(go_sum().splitlines()) - 3)

    def test_fix_is_idempotent_once_applied(self):
        _, mod, sums = drop_deleted_module(go_mod(), go_sum())
        self.assertEqual(drop_deleted_module(mod, sums), ("upstream", mod, sums))

    def test_upstream_fix_is_left_alone(self):
        mod, sums = go_mod(pin="v0.0.0-20270101000000-abcdefabcdef", ons=False), go_sum(ons=False)
        self.assertEqual(drop_deleted_module(mod, sums), ("upstream", mod, sums))

    def test_unknown_pin_requires_review(self):
        with self.assertRaisesRegex(ValueError, "Unknown dis-vulncheck pin"):
            drop_deleted_module(go_mod(pin="v0.0.0-20260101000000-123456123456"), go_sum())

    def test_direct_requirement_requires_review(self):
        with self.assertRaisesRegex(ValueError, "directly"):
            drop_deleted_module(go_mod(ons_suffix=""), go_sum())

    def test_unparsed_reference_requires_review(self):
        mod = go_mod(ons=False) + "replace github.com/ONSdigital/dp-mocking => ./local\n"
        with self.assertRaisesRegex(ValueError, "Unexpected ONSdigital reference"):
            drop_deleted_module(mod, go_sum(ons=False))

    def test_missing_checksums_require_review(self):
        with self.assertRaisesRegex(ValueError, "checksums"):
            drop_deleted_module(go_mod(), go_sum(pin="v0.0.0-20250101000000-000000000000"))


if __name__ == "__main__":
    unittest.main()
