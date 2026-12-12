"""MW05E manifest tool (Windows and Termux). LAB ONLY.

python mw05e_manifest.py write  <dir>   create <dir>/SHA256SUMS (LF; refuses if it exists); prints its sha256
python mw05e_manifest.py verify <dir>   re-hash every listed file; exit 0 only if all match, none is missing, no entry
                                        is duplicated or escapes <dir>, and no file is unlisted
"""

import hashlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mw05e_common as C  # noqa: E402

if len(sys.argv) != 3 or sys.argv[1] not in ("write", "verify"):
    sys.exit(__doc__)
d = os.path.abspath(sys.argv[2])
if sys.argv[1] == "write":
    print("SHA256SUMS sha256:", C.write_manifest(d))
    sys.exit(0)
listed, bad, missing, invalid = set(), [], [], []
with open(os.path.join(d, "SHA256SUMS"), encoding="ascii") as f:
    for ln in f:
        h, sep, rel = ln.rstrip("\n").partition(" *")
        norm = os.path.normpath(rel)
        if not sep or len(h) != 64 or rel in listed or os.path.isabs(rel) or norm.startswith("..") or norm == "SHA256SUMS":
            invalid.append(rel)
            continue
        listed.add(rel)
        p = os.path.join(d, rel)
        if not os.path.isfile(p):
            missing.append(rel)
            continue
        with open(p, "rb") as g:
            if hashlib.sha256(g.read()).hexdigest() != h:
                bad.append(rel)
present = {os.path.relpath(os.path.join(r, n), d).replace(os.sep, "/") for r, _, fs in os.walk(d) for n in fs} - {"SHA256SUMS"}
unlisted = sorted(present - listed)
print(f"listed={len(listed)} mismatched={bad} missing={missing} invalid_entries={invalid} unlisted={unlisted}")
sys.exit(0 if not (bad or missing or invalid or unlisted) else 1)
