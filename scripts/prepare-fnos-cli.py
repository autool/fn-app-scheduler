"""Stage verified fnOS CLI binaries and upstream notices for the FPK."""

import argparse
import gzip
import hashlib
from pathlib import Path
import time
from urllib.request import urlopen


VERSION = "0.7.0"
REPOSITORY = "fnnas-labs/fnos-cli-skill"
LICENSE_REF = "6fc25dea4213bc5ef6424511b2fc2621411e5bc3"
BINARIES = {
    "linux-x64": "6d4d110cf3aedc0e5d5c6df305de1c0e9b4342547a8f2294fce4e63e135aea38",
    "linux-arm64": "f4ab12d894fcbf328733b4d3ed0fa4cda604b2f3627d65d83e369f8e0f81fb93",
}


def download(url, max_size):
    for attempt in range(3):
        try:
            with urlopen(url, timeout=20) as response:
                data = response.read(max_size + 1)
            if not 0 < len(data) <= max_size:
                raise ValueError("Unexpected download size")
            return data
        except OSError:
            if attempt == 2:
                raise
            time.sleep(1)


def main():
    options = argparse.ArgumentParser(description=__doc__)
    options.add_argument("--app-directory", type=Path,
                         default=Path(__file__).resolve().parents[1] / "fn-app-scheduler" / "app")
    options.add_argument("--cache", type=Path, help="Directory with previously downloaded fnos-cli binaries and notices")
    args = options.parse_args()
    destination = args.app_directory / "vendor" / "fnos-cli"
    destination.mkdir(parents=True, exist_ok=True)
    for arch, expected in BINARIES.items():
        cached = args.cache / f"fnos-cli-{arch}" if args.cache else None
        if cached and cached.is_file():
            contents = cached.read_bytes()
        else:
            url = f"https://github.com/{REPOSITORY}/releases/download/v{VERSION}/fnos-cli-{VERSION}-{arch}.gz"
            contents = gzip.decompress(download(url, 4_000_000))
        if hashlib.sha256(contents).hexdigest() != expected:
            raise ValueError(f"Unexpected fnOS CLI checksum for {arch}")
        binary = destination / arch
        binary.write_bytes(contents)
        binary.chmod(0o755)
    for name, cached_name in (("LICENSE", "fn-reference-LICENSE"), ("THIRD_PARTY_NOTICES.txt", "fn-reference-NOTICES.txt")):
        cached = args.cache / cached_name if args.cache else None
        url = f"https://raw.githubusercontent.com/{REPOSITORY}/{LICENSE_REF}/{name}"
        text = cached.read_bytes() if cached and cached.is_file() else download(url, 4_000_000)
        (destination / name).write_bytes(text)


if __name__ == "__main__":
    main()
