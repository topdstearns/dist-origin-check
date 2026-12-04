"""Recheck two public artifacts from the same packaging release."""

import hashlib
import tempfile
from pathlib import Path
from urllib.request import urlopen

from dist_origin_check.audit import audit


ARTIFACTS = (
    ("https://conda.anaconda.org/conda-forge/noarch/packaging-26.0-pyhcf101f3_0.conda",
     "c1fc0f953048f743385d31c468b4a678b3ad20caffdeaa94bed85ba63049fd58", "local-file-origin"),
    ("https://files.pythonhosted.org/packages/b7/b9/c538f279a4e237a006a2c98387d081e9eb060d203d8ed34467cc0f0b9b53/packaging-26.0-py3-none-any.whl",
     "b36f1fef9334a5588b4166f8bcd26a14e521f2b55e6b9de3aaa80d3ff7a37529", "no-local-file-origin"),
)


def main():
    with tempfile.TemporaryDirectory() as directory:
        for url, expected_hash, expected_result in ARTIFACTS:
            package = Path(directory) / url.rsplit("/", 1)[-1]
            with urlopen(url, timeout=30) as response:
                data = response.read()
            if hashlib.sha256(data).hexdigest() != expected_hash:
                raise ValueError(f"Published digest mismatch for {package.name}")
            package.write_bytes(data)
            result = audit(package)
            if result["result"] != expected_result:
                raise ValueError(f"Unexpected result for {package.name}")
            print(package.name, result["result"])


if __name__ == "__main__":
    main()
