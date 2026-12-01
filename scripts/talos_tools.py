"""Drop a deleted Go module from the pinned Talos tools dependency graph.

Talos' tools module required github.com/shanduur/dis-vulncheck at a version
that pulled in github.com/ONSdigital/dp-api-clients-go/v2, which requires
github.com/ONSdigital/dp-mocking v0.11.0. That module was deleted and the Go
proxy no longer serves it, so `go mod download` fails on every fresh builder.
Upstream fixed this on main (siderolabs/talos 72085fb, "chore: bump
dis-vulncheck"); this applies the same change to releases that predate it.
"""
import re

BROKEN = "github.com/ONSdigital/"
TOOL = "github.com/shanduur/dis-vulncheck"
FIXED = "v0.0.0-20261125101115-22f75d7796f5"
FIXED_SUMS = (
    f"{TOOL} {FIXED} h1:g5DbiHJX6WhkNP80aPmyaMhEpolK7x1tv8lxo96GbfI=",
    f"{TOOL} {FIXED}/go.mod h1:+ne55RN5utg2kTRN5MdyWXSHFSfIpwBgeE6Aclr+zNw=",
)
# Pins whose go.mod requirements are a superset of the fixed version's, at the
# same versions, so the bump removes requirements and adds none.
REPLACEABLE = {
    "v0.0.0-20260708185140-0c30eb543ad8",
    "v0.0.0-20261117175657-ec6f5ad907fc",
}
REQUIREMENT = re.compile(r"\t(\S+) (\S+)( // indirect)?")


def drop_deleted_module(go_mod, go_sum):
    """Return (state, go_mod, go_sum); state is "upstream" or "apply"."""
    mod_lines = go_mod.splitlines()
    requirements = [(i, m) for i, line in enumerate(mod_lines) if (m := REQUIREMENT.fullmatch(line))]
    broken = {i for i, m in requirements if m[1].startswith(BROKEN)}
    if BROKEN in go_mod and not broken:
        raise ValueError("Unexpected ONSdigital reference in Talos tools go.mod; review required")
    if not broken:
        return "upstream", go_mod, go_sum
    if not all(m[3] for i, m in requirements if i in broken):
        raise ValueError("Talos tools require an ONSdigital module directly; review required")
    tool = [(i, m) for i, m in requirements if m[1] == TOOL]
    if len(tool) != 1 or tool[0][1][2] not in REPLACEABLE:
        raise ValueError("Unknown dis-vulncheck pin in Talos tools; dependency review required")
    index, match = tool[0]
    old = match[2]
    mod_lines[index] = f"\t{TOOL} {FIXED}{match[3] or ''}"
    mod_lines = [line for i, line in enumerate(mod_lines) if i not in broken]

    sum_lines = go_sum.splitlines()
    stale = [i for i, line in enumerate(sum_lines) if line.startswith(f"{TOOL} {old}")]
    if len(stale) != 2 or stale[1] != stale[0] + 1:
        raise ValueError("Unexpected dis-vulncheck checksums in Talos tools go.sum; review required")
    sum_lines[stale[0]:stale[1] + 1] = FIXED_SUMS
    sum_lines = [line for line in sum_lines if not line.startswith(BROKEN)]

    new_mod = "\n".join(mod_lines) + "\n"
    new_sum = "\n".join(sum_lines) + "\n"
    if BROKEN in new_mod or BROKEN in new_sum:
        raise ValueError("ONSdigital modules remain in Talos tools after the fix; review required")
    return "apply", new_mod, new_sum


def prepare(source):
    go_mod = source / "tools/go.mod"
    go_sum = source / "tools/go.sum"
    state, new_mod, new_sum = drop_deleted_module(go_mod.read_text(), go_sum.read_text())
    if state == "apply":
        go_mod.write_text(new_mod)
        go_sum.write_text(new_sum)
    print(f"Deleted dp-mocking module fix: {state}")
