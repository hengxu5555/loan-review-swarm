"""Fetch one public, immutable source archive without Git or credentials."""

import argparse
import hashlib
import io
import tarfile
import urllib.request
from pathlib import Path

REVISION = "585bc7bc02f9cae1fe8b3819106ec8ed2b76b106"
SHA256 = "1c3b9efdc1ae6b646e24d1245c8ec906c8775ac21a67e70b28b9aafad2cf5913"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--archive", type=Path, help="Use an already downloaded archive; still verify its hash")
    args = parser.parse_args()
    if args.out.exists():
        raise ValueError("Output must be a fresh directory; existing files will not be overwritten")
    if args.archive:
        data = args.archive.read_bytes()
    else:
        url = f"https://codeload.github.com/openJiuwen-ai/agent-core/tar.gz/{REVISION}"
        with urllib.request.urlopen(url, timeout=60) as response:
            data = response.read()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("Public archive hash changed; re-review it instead of silently accepting new source")
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        archive.extractall(args.out, filter="data")
    print(args.out / f"agent-core-{REVISION}")


if __name__ == "__main__":
    main()
