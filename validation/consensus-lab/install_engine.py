"""Install the original consensus engine modules where the candidate expects them.

runtime/nexus/compute/consensus_engine.py loads the original engine, read only,
from C:\\Nexus-v31-auditoria (DEFAULT_SOURCE). The package carries those six
modules in validation/consensus-lab/engine_original/. Rules:

* a missing file is copied and marked read only;
* an existing file must match ENGINE_SHA256.json byte for byte;
* a different existing file is never overwritten: installation stops.

    python validation\\consensus-lab\\install_engine.py            # install or verify
    python validation\\consensus-lab\\install_engine.py --check    # verify only, change nothing
"""
import hashlib
import json
import os
import shutil
import stat
import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parent / 'engine_original'
TARGET = Path(r'C:\Nexus-v31-auditoria')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(check_only):
    expected = json.loads((SOURCE / 'ENGINE_SHA256.json').read_text(encoding='utf-8'))
    problems = 0
    for name, digest in sorted(expected.items()):
        src, dst = SOURCE / name, TARGET / name
        if sha(src) != digest:
            print(f'FAIL  {name}: packaged copy does not match ENGINE_SHA256.json')
            problems += 1
        elif dst.is_file():
            if sha(dst) == digest:
                print(f'OK    {dst}')
            else:
                print(f'FAIL  {dst}: exists with different content (not overwritten)')
                problems += 1
        elif check_only:
            print(f'MISS  {dst}')
            problems += 1
        else:
            TARGET.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            os.chmod(dst, stat.S_IREAD)
            print(f'COPY  {dst}' if sha(dst) == digest else f'FAIL  {dst}: copy mismatch')
            problems += sha(dst) != digest
    print('ENGINE', 'OK' if not problems else f'FAIL ({problems})')
    return 0 if not problems else 1


if __name__ == '__main__':
    sys.exit(main('--check' in sys.argv[1:]))
