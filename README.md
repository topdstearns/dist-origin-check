# dist-origin-check

Check whether a built Python wheel or conda package records a local `file:` URL in the installation metadata used by `pip freeze`. Such a record can put a build machine’s directory in a requirements file, leaving another machine unable to install it. Spinal Cord Toolbox reported a release job failing this way. [Downstream report](https://github.com/spinalcordtoolbox/spinalcordtoolbox/issues/5150) · [Conda packaging discussion](https://github.com/prefix-dev/rattler-build/issues/2508)

## Check a package before publishing it

With Python 3.11 or later, install from the checkout and pass one or more built artifacts. The scanner reads them locally without installing or executing their contents.

```sh
python -m pip install .
dist-origin-check path/to/package.conda path/to/distribution.whl
```

The JSON report identifies each input by its one-based position and lists the distribution names found in active `direct_url.json` records. URLs, source directories and input paths are omitted. Python applications can call `dist_origin_check.audit.audit(path)` directly.

| Exit | Meaning |
| ---: | --- |
| 0 | Every input was inspected and no installed origin record had the `file:` scheme. |
| 1 | At least one inspected package carries a `file:` origin. |
| 2 | At least one input could not be fully inspected. Other inputs still receive results. |

## Reproduce a published failure

The conda-forge `packaging` 26.0 build named in the downstream report contains a local origin. The PyPI wheel for the same version has no recorded local origin. This check downloads the two public artifacts into a temporary directory, verifies the registry SHA-256 digests and compares the results.

```sh
python examples/verify_public.py
```

| Artifact | Expected result |
| --- | --- |
| `packaging-26.0-pyhcf101f3_0.conda` | `local-file-origin` |
| `packaging-26.0-py3-none-any.whl` | `no-local-file-origin` |

The artifacts come from the public conda-forge channel and PyPI. [Conda-forge feedstock report](https://github.com/conda-forge/packaging-feedstock/issues/37) · [PyPI release files](https://pypi.org/project/packaging/26.0/#files)

## Fix a local origin in a conda recipe

Build the wheel in the recipe’s host environment, then ask pip to resolve the distribution by name from that local wheel directory. For OpenGeoToolkit 0.3.1, the original conda artifact produced a local file reference in `pip freeze`. The rebuilt artifact produced `opengeotoolkit==0.3.1`. We installed each package and checked the actual freeze output. [Tested recipe](https://github.com/conda-forge/staged-recipes/pull/35981/files)

```sh
python -m pip wheel . --no-deps --no-build-isolation --wheel-dir wheels
python -m pip install --no-index --no-deps --find-links wheels opengeotoolkit==0.3.1
```

## Scope

The checker reads `.whl`, conda `.conda`, and legacy conda `.tar.bz2` files. For a wheel it checks the installation root and the `purelib` and `platlib` data directories. For conda it checks the installable payload’s Python `site-packages` directories. Examples, recipe metadata and bundled test files are outside those locations. Python 3.14 and later use standard-library Zstandard support. Earlier supported Python versions use `backports.zstd`.

A `file:` origin is normal when someone intentionally installs from a local directory. This tool is intended for redistributable build outputs. A passing result covers this single metadata field. Remote URL availability, byte-for-byte reproducibility and other sources of machine paths require separate checks. [Python direct URL specification](https://packaging.python.org/en/latest/specifications/direct-url/)

## Development

Install the local checkout, then run `python -m unittest discover -s tests -v`. Synthetic regression cases and reports that identify the public package build are welcome. The initial implementation and tests were developed with OpenAI Codex.
