"""Inspect PEP 610 metadata without installing the package or displaying its URLs."""

import json
import lzma
import re
import stat
import tarfile
import zipfile
import zlib
from pathlib import Path
from urllib.parse import urlsplit

try:
    from compression import zstd
except ImportError:  # Python 3.11–3.13
    from backports import zstd


MAX_RECORD = 1024 * 1024
WHEEL_ROOT = re.compile(r"(?:[^/]+\.data/(?:purelib|platlib)/)?")
CONDA_ROOT = re.compile(r"(?:site-packages|[Ll]ib/(?:python[0-9]+\.[0-9]+t?/)?site-packages)/")
DIST_NAME = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?")


class AuditError(ValueError):
    """A stable diagnostic code which contains no input paths or URL values."""


def _json_record(stream):
    data = stream.read(MAX_RECORD + 1)
    if len(data) > MAX_RECORD:
        raise AuditError("oversized-metadata")
    try:
        document = json.loads(data)
    except (ValueError, RecursionError) as exc:
        raise AuditError("invalid-metadata") from exc
    if not isinstance(document, dict):
        raise AuditError("invalid-metadata")
    return document


def _record_location(member, layout):
    while member.startswith("./"):
        member = member[2:]
    if not member.endswith(".dist-info/direct_url.json"):
        return None
    folder = member.removesuffix("/direct_url.json")
    prefix, sep, _ = folder.rpartition("/")
    if not layout.fullmatch(prefix + sep):
        return None
    return folder


def _read_origin(stream, folder, findings):
    if folder in findings:
        raise AuditError("duplicate-origin")
    metadata = _json_record(stream)
    url = metadata.get("url")
    if not isinstance(url, str) or not url.strip():
        raise AuditError("invalid-origin")
    try:
        origin = urlsplit(url)
    except ValueError as exc:
        raise AuditError("invalid-origin") from exc
    if not origin.scheme or re.match(r"^[a-zA-Z]:[\\/]", url) or not (origin.path or origin.netloc):
        raise AuditError("invalid-origin")
    dist_info = folder.rsplit("/", 1)[-1]
    name, _, version = dist_info.removesuffix(".dist-info").rpartition("-")
    name = re.sub(r"[-_.]+", "-", name).lower() if version and DIST_NAME.fullmatch(name) else None
    findings[folder] = {"distribution": name, "origin": "file" if origin.scheme == "file" else "other-url"}


def _tar_records(archive, findings, require_index=False):
    has_index = False
    for member in archive:
        if require_index and member.name.removeprefix("./") == "info/index.json":
            if has_index or not member.isfile():
                raise AuditError("invalid-conda-package")
            with archive.extractfile(member) as stream:
                index = _json_record(stream)
                has_index = isinstance(index.get("name"), str) and isinstance(index.get("version"), str)
            if not has_index:
                raise AuditError("invalid-conda-package")
        dist = _record_location(member.name, CONDA_ROOT)
        if dist is None:
            continue
        if not member.isfile():
            raise AuditError("non-file-origin")
        with archive.extractfile(member) as stream:
            _read_origin(stream, dist, findings)
    if require_index and not has_index:
        raise AuditError("invalid-conda-package")


def _wheel_records(archive, findings):
    members = archive.namelist()
    headers = [name for name in members if re.fullmatch(r"[^/]+\.dist-info/WHEEL", name)]
    if len(headers) != 1 or members.count(headers[0].removesuffix("WHEEL") + "METADATA") != 1:
        raise AuditError("invalid-wheel")
    for member in archive.infolist():
        dist = _record_location(member.filename, WHEEL_ROOT)
        if dist is None:
            continue
        if stat.S_ISLNK(member.external_attr >> 16):
            raise AuditError("non-file-origin")
        with archive.open(member) as stream:
            _read_origin(stream, dist, findings)


def _conda_records(archive, findings):
    headers = [item for item in archive.infolist() if item.filename == "metadata.json"]
    payloads = [item for item in archive.infolist() if re.fullmatch(r"pkg-[^/]+\.tar\.zst", item.filename)]
    infos = [item for item in archive.infolist() if re.fullmatch(r"info-[^/]+\.tar\.zst", item.filename)]
    if len(headers) != 1 or len(payloads) != 1 or len(infos) != 1:
        raise AuditError("invalid-conda-package")
    with archive.open(headers[0]) as stream:
        if _json_record(stream).get("conda_pkg_format_version") != 2:
            raise AuditError("unsupported-conda-format")
    with archive.open(payloads[0]) as source, zstd.ZstdFile(source, "rb") as decoded:
        with tarfile.open(fileobj=decoded, mode="r|") as archive_tar:
            _tar_records(archive_tar, findings)


def audit(path):
    """Return a JSON-serializable report, or raise AuditError with a path-free code."""
    path = Path(path)
    name = path.name.lower()
    findings = {}
    try:
        if name.endswith(".tar.bz2"):
            kind = "conda-v1"
            with tarfile.open(path, "r|bz2") as archive:
                _tar_records(archive, findings, require_index=True)
        elif name.endswith((".whl", ".conda")):
            with zipfile.ZipFile(path) as archive:
                if name.endswith(".whl"):
                    kind = "wheel"
                    _wheel_records(archive, findings)
                else:
                    kind = "conda-v2"
                    _conda_records(archive, findings)
        else:
            raise AuditError("unsupported-format")
    except AuditError:
        raise
    except (OSError, EOFError, zipfile.BadZipFile, tarfile.TarError, zstd.ZstdError,
            zlib.error, lzma.LZMAError, RuntimeError) as exc:
        raise AuditError("unreadable-archive") from exc
    records = [findings[key] for key in sorted(findings)]
    local = any(record["origin"] == "file" for record in records)
    return {"format": kind, "result": "local-file-origin" if local else "no-local-file-origin", "origins": records}
