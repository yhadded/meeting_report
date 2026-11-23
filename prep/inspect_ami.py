import sys
from pathlib import Path

root = Path(sys.argv[1])

for folder in ["words", "segments"]:
    files = sorted((root / folder).glob("ES2008a*"))
    print(f"\n{folder}/  ({len(files)} ES2008a files)")
    for path in files:
        print(f"  {path.name}   ({path.stat().st_size} bytes)")
    if files:
        print(f"\nFirst 15 lines of {files[0].name}:")
        with open(files[0], encoding="latin-1") as f:
            for number, line in enumerate(f):
                if number == 15:
                    break
                print(line.rstrip())