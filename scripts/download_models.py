"""Download the two AI models (10 MB together) to models/.

    python -m scripts.download_models

- YOLO26 Nano finds people. From Ultralytics (AGPL-3.0 licence).
- person-reidentification-retail-0277 compares people between cameras. From Intel's
  Open Model Zoo (Apache License 2.0).

Each file is checked against a known checksum before it is saved. Files that are
already there are never replaced.
"""

import hashlib
import sys
import urllib.request

from app.config import settings

YOLO = "https://github.com/ultralytics/assets/releases/download/v8.4.0/"
REID = (
    "https://storage.openvinotoolkit.org/repositories/open_model_zoo/2023.0/models_bin/1/"
    "person-reidentification-retail-0277/FP16/"
)
# File name -> (address, kind of checksum, checksum)
FILES = {
    "yolo26n.pt": (
        YOLO,
        "sha256",
        "9b09cc8bf347f0fc8a5f7657480587f25db09b34bf33b0652110fb03a8ad4fef",
    ),
    "person-reidentification-retail-0277.xml": (
        REID,
        "sha384",
        "554b403108fea776cb54c971c4c8acfaaeaae3884b5945eefbcbad8b9ed3c84f"
        "0382cb72c666c02c07129826a668d79e",
    ),
    "person-reidentification-retail-0277.bin": (
        REID,
        "sha384",
        "0466aa71c44a14aa902a609c6500f4bc087cabbfa09c1e5bfb309f0a7e89fcdd"
        "9971e0359663e31803e3611bfa4d2353",
    ),
}


def main() -> int:
    problems = 0
    settings.models_dir.mkdir(exist_ok=True)
    for name, (address, kind, checksum) in FILES.items():
        path = settings.models_dir / name
        if path.exists():
            if hashlib.new(kind, path.read_bytes()).hexdigest() == checksum:
                print(f"Already there: {path}")
            else:
                print(f"{path} is a different or damaged file. Move it away, then try again.")
                problems += 1
            continue
        try:
            with urllib.request.urlopen(address + name, timeout=60) as response:
                content = response.read()
        except OSError as error:
            print(f"Cannot download {name}: {error}")
            problems += 1
            continue
        if hashlib.new(kind, content).hexdigest() != checksum:
            print(f"{name} does not match its checksum, so it was not saved")
            problems += 1
            continue
        path.write_bytes(content)
        print(f"Saved {path}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
