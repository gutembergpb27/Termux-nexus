"""MW06: pack a client evidence directory into a NEW zip with forward-slash entry names (LAB ONLY).

Usage: python -I -B zip_evidence.py <evidence dir> <NEW .zip>
The top-level folder name is kept inside the zip; nothing outside <evidence dir> is read.
"""
import os
import sys
import zipfile

if len(sys.argv) != 3:
    sys.exit(__doc__)
src, dst = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
if not os.path.isdir(src):
    sys.exit("not a directory: " + src)
base = os.path.dirname(src)
entries = []
for root, dirs, files in os.walk(src):
    dirs.sort()
    for f in files:
        p = os.path.join(root, f)
        entries.append((os.path.relpath(p, base).replace(os.sep, "/"), p))
with zipfile.ZipFile(dst, "x", zipfile.ZIP_DEFLATED) as z:
    for arc, p in sorted(entries):
        z.write(p, arc)
print(f"{len(entries)} files -> {os.path.basename(dst)}")
