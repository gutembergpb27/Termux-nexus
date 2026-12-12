"""MW05E: generate a NEW HMAC secret for one experiment (LAB ONLY).

python mw05e_secret.py new         prints a fresh 64-hex secret ONCE on this console (nothing is written to disk) and
                                   its fingerprint. Type it into the hidden prompts of the server (Termux) and of the
                                   client (Windows). Never paste it into a chat, a file or a document; discard it after
                                   the experiment. Previous secrets (MW03/MW04C) must never be reused.
python mw05e_secret.py fingerprint asks for a secret at a hidden prompt and prints only its fingerprint (to compare the
                                   two devices before testing).
"""

import os
import secrets
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mw05e_common as C  # noqa: E402

if len(sys.argv) != 2 or sys.argv[1] not in ("new", "fingerprint"):
    sys.exit(__doc__)
if sys.argv[1] == "new":
    s = secrets.token_hex(32)
    print("NEW SECRET (shown once, not stored):", s)
    print("fingerprint:", C.fingerprint(s))
else:
    print("fingerprint:", C.fingerprint(C.read_secret()))
