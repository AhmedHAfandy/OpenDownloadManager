#!/usr/bin/env python3
"""Shows exactly which GitHub Actions your workflow files use and whether they are the expected,
SHA-pinned (Node 24) versions. Stdlib only, offline.

    python scripts/check_workflows.py                  # the files on disk
    python scripts/check_workflows.py --rev 62d1a73    # the files as stored in a git commit of THIS clone

Exit code 0 = every `uses:` is the expected pinned version; 1 = anything else (or no workflow files at all)."""
import argparse
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WF_DIR = ".github/workflows"
# action -> (commit SHA, release line).  Update together with the workflows (see CHANGELOG).
EXPECTED = {
    "actions/checkout": ("3d3c42e5aac5ba805825da76410c181273ba90b1", "v7"),
    "actions/setup-python": ("6d4fd22b20465ccc0f7354476588e8df7c9ca0e0", "v7"),
    "actions/upload-artifact": ("cf430e030ddbb5b0abf93d22962f4752f3646cd9", "v7"),
    "softprops/action-gh-release": ("76df9a0d4636bcedaa4271df5a97749b18adabf5", "v3"),
}
USES = re.compile(r"^\s*-?\s*uses:\s*([^\s@]+)@(\S+)")


def read_files(rev):
    files = {}
    if rev:
        names = subprocess.run(["git", "-C", ROOT, "ls-tree", "-r", "--name-only", rev, "--", WF_DIR],
                               capture_output=True, text=True)
        if names.returncode != 0:
            sys.exit(f"git cannot read revision {rev!r}: {names.stderr.strip()}")
        for n in names.stdout.split():
            if n.endswith((".yml", ".yaml")):
                files[n] = subprocess.run(["git", "-C", ROOT, "show", f"{rev}:{n}"], capture_output=True,
                                          text=True, encoding="utf-8").stdout
    else:
        d = os.path.join(ROOT, WF_DIR)
        if os.path.isdir(d):
            for f in sorted(os.listdir(d)):
                if f.endswith((".yml", ".yaml")):
                    files[f"{WF_DIR}/{f}"] = open(os.path.join(d, f), encoding="utf-8").read()
    return files


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rev", help="git revision (commit, tag or branch) of this clone to inspect")
    args = ap.parse_args()
    files = read_files(args.rev)
    where = f"git revision {args.rev}" if args.rev else "files on disk"
    if not files:
        print(f"ERROR: no workflow files found in {where} ({WF_DIR}/). The hidden .github folder was not uploaded?")
        return 1
    bad = 0
    print(f"Workflow files in {where}: {', '.join(sorted(files))}\n")
    for name, text in sorted(files.items()):
        for no, line in enumerate(text.splitlines(), 1):
            m = USES.match(line)
            if not m:
                continue
            repo, ref = m.group(1), m.group(2)
            exp = EXPECTED.get(repo)
            if re.fullmatch(r"[0-9a-f]{40}", ref):
                status = "OK" if exp and ref == exp[0] else "UNEXPECTED SHA"
            else:
                status = "OLD: moving tag, not SHA-pinned"
            bad += status != "OK"
            print(f"{os.path.basename(name):18} line {no:3}  {repo}@{ref[:12] + '…' if len(ref) == 40 else ref:<28} {status}")
    print()
    if bad:
        print(f"RESULT: {bad} action reference(s) are NOT the expected versions. Expected pins:")
        for repo, (sha, v) in EXPECTED.items():
            print(f"   {repo}@{sha}  # {v}")
        return 1
    print("RESULT: every action is the expected SHA-pinned version.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
