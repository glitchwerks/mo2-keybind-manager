"""Prepare local binding-only WebEngine inputs from verified vendor archives."""

import argparse
import hashlib
import io
import json
import os
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

from keybind_manager.webview_dependencies import VARIANTS, RuntimeVariant

MAX_VENDOR_BYTES = 32 * 1024 * 1024


def verified_bytes(data: bytes, digest: str, description: str) -> bytes:
    """Reject mismatched vendor archives or extracted binary members."""
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Unexpected SHA-256: {description}")
    return data


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Only request the exact pinned URL, even when a server sends a redirect."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _cache_input(cache: Path, url: str, digest: str, *, offline: bool) -> Path:
    """Reuse a verified archive or publish a complete, verified vendor download."""
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.netloc:
        raise ValueError("Vendor input must use HTTPS")
    path = cache / Path(parts.path).name
    if path.is_symlink() or path.resolve() != Path(os.path.abspath(path)):
        raise ValueError(f"Linked vendor cache input: {path}")
    if path.exists():
        if not path.is_file():
            raise ValueError(f"Vendor cache input is not a regular file: {path}")
        verified_bytes(path.read_bytes(), digest, path.name)
        return path
    if offline:
        raise FileNotFoundError(f"Missing vendor cache input: {path}")

    opener = urllib.request.build_opener(_NoRedirect())
    with opener.open(url, timeout=60) as response:
        data = response.read(MAX_VENDOR_BYTES + 1)
    if len(data) > MAX_VENDOR_BYTES:
        raise ValueError(f"Vendor archive exceeds the download limit: {path.name}")
    verified_bytes(data, digest, path.name)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=cache, prefix=".download-", delete=False) as handle:
            temporary = Path(handle.name)
            handle.write(data)
        # Windows rename and POSIX hard-link publication both fail if the
        # destination exists. Concurrent downloads never replace a cache input.
        if os.name == "nt":
            temporary.rename(path)
        else:
            os.link(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return path


def vendor_inputs(
    variant: RuntimeVariant, cache: Path, *, offline: bool = False
) -> tuple[Path, ...]:
    """Get the three pinned archive inputs, in wheel/source/Python order."""
    if cache.is_symlink() or cache.resolve() != Path(os.path.abspath(cache)):
        raise ValueError(f"Linked vendor cache directory: {cache}")
    if not offline:
        cache.mkdir(parents=True, exist_ok=True)
    if not cache.is_dir():
        raise FileNotFoundError(f"Missing vendor cache directory: {cache}")
    return tuple(
        _cache_input(cache, url, digest, offline=offline)
        for url, digest in (
            (variant.wheel_url, variant.wheel_sha256),
            (variant.sdist_url, variant.sdist_sha256),
            (variant.python_zip_url, variant.python_zip_sha256),
        )
    )


def _validate_destinations(output: Path, archive_output: Path | None) -> None:
    destinations = [output]
    if archive_output is not None:
        destinations.append(archive_output)
        if archive_output.resolve().is_relative_to(output.resolve()):
            raise ValueError("Archive destination must be outside the bundle directory")
    for destination in destinations:
        if destination.exists() or destination.is_symlink():
            raise FileExistsError(destination)
        if not destination.parent.is_dir():
            raise FileNotFoundError(destination.parent)


def build_bundle(
    variant: RuntimeVariant,
    wheel: Path,
    python_zip: Path,
    output: Path,
    *,
    sdist: Path,
    archive_output: Path | None = None,
) -> None:
    """Prepare a new local support bundle and optional deterministic ZIP."""
    _validate_destinations(output, archive_output)

    wheel_data = verified_bytes(wheel.read_bytes(), variant.wheel_sha256, "PyQt WebEngine wheel")
    python_data = verified_bytes(
        python_zip.read_bytes(), variant.python_zip_sha256, "CPython archive"
    )
    source_data = verified_bytes(sdist.read_bytes(), variant.sdist_sha256, "PyQt WebEngine source")
    with (
        zipfile.ZipFile(io.BytesIO(wheel_data)) as bindings,
        zipfile.ZipFile(io.BytesIO(python_data)) as python,
        tarfile.open(fileobj=io.BytesIO(source_data), mode="r:gz") as source,
    ):
        payload = {
            f"PyQt6/{name}": verified_bytes(bindings.read(f"PyQt6/{name}"), digest, name)
            for name, digest in variant.bindings.items()
        }
        payload["python3.dll"] = verified_bytes(
            python.read("python3.dll"), variant.forwarder_sha256, "python3.dll"
        )
        payload["CPython-LICENSE.txt"] = python.read("LICENSE.txt")
        member = source.getmember(f"PyQt6_WebEngine-{variant.webengine}/LICENSE")
        if not member.isfile():
            raise ValueError("Expected a regular LICENSE file in PyQt source")
        with source.extractfile(member) as license_file:
            payload["PyQt6-WebEngine-LICENSE.txt"] = license_file.read()
    payload[f"source/PyQt6_WebEngine-{variant.webengine}.tar.gz"] = source_data
    payload["manifest.json"] = json.dumps(
        {
            "mo2_version": variant.mo2,
            "runtime": variant.runtime,
            "webengine_version": variant.webengine,
            "wheel_url": variant.wheel_url,
            "wheel_sha256": variant.wheel_sha256,
            "sdist_url": variant.sdist_url,
            "sdist_sha256": variant.sdist_sha256,
            "python_zip_url": variant.python_zip_url,
            "python_zip_sha256": variant.python_zip_sha256,
            "cpython_source_url": f"https://github.com/python/cpython/tree/v{variant.python}",
            "bindings": variant.bindings,
            "forwarder_sha256": variant.forwarder_sha256,
            "webengine_license": "GPL-3.0 (PyPI distribution)",
            "source_build_notes": [
                "Local qualification artifact, extracted from the verified vendor wheel and "
                "CPython archive; the binaries were not rebuilt.",
                "The matching upstream PyQt source distribution contains SIP build configuration. "
                "Upstream documents building with pip or sip-install and Qt qmake on PATH.",
                "Use the matching Qt SDK, Python, PyQt and SIP build tools. Exact vendor binary "
                "reproduction and full corresponding build-source requirements remain unverified.",
                "Review applicable license, notice and corresponding-source obligations before "
                "public redistribution. Obtain native Qt dependencies locally from matching MO2.",
                "https://www.riverbankcomputing.com/software/pyqtwebengine/",
                "https://www.gnu.org/licenses/gpl-3.0.html",
            ],
        },
        indent=2,
    ).encode("utf-8")

    output.mkdir()
    (output / "PyQt6").mkdir()
    (output / "source").mkdir()
    for name, data in payload.items():
        with (output / name).open("xb") as handle:
            handle.write(data)
    if archive_output is not None:
        with zipfile.ZipFile(archive_output, mode="x") as archive:
            for name, data in sorted(payload.items()):
                info = zipfile.ZipInfo(name)
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mo2-version", choices=VARIANTS, required=True)
    parser.add_argument("--wheel", type=Path)
    parser.add_argument("--sdist", type=Path)
    parser.add_argument("--python-zip", type=Path)
    parser.add_argument("--vendor-cache", type=Path, help="Reuse or fetch pinned vendor archives")
    parser.add_argument("--offline", action="store_true", help="Require already cached archives")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--archive-output", type=Path)
    args = parser.parse_args()
    explicit = (args.wheel, args.sdist, args.python_zip)
    if args.vendor_cache is not None:
        if any(value is not None for value in explicit):
            parser.error("--vendor-cache cannot be combined with explicit archive paths")
    elif args.offline or not all(value is not None for value in explicit):
        parser.error("Specify --vendor-cache or all of --wheel, --sdist and --python-zip")

    _validate_destinations(args.output, args.archive_output)
    variant = VARIANTS[args.mo2_version]
    if args.vendor_cache is not None:
        if args.vendor_cache.resolve().is_relative_to(args.output.resolve()):
            parser.error("Vendor cache must be outside the new bundle directory")
        wheel, sdist, python_zip = vendor_inputs(variant, args.vendor_cache, offline=args.offline)
    else:
        wheel, sdist, python_zip = explicit
    build_bundle(
        variant,
        wheel,
        python_zip,
        args.output,
        sdist=sdist,
        archive_output=args.archive_output,
    )
    print(f"Verified local WebEngine inputs: {args.output}")


if __name__ == "__main__":
    main()
