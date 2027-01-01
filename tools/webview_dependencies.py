"""Prepare local binding-only WebEngine inputs from verified vendor archives."""

import argparse
import hashlib
import io
import json
import tarfile
import zipfile
from pathlib import Path

from keybind_manager.webview_dependencies import VARIANTS, RuntimeVariant


def verified_bytes(data: bytes, digest: str, description: str) -> bytes:
    """Reject mismatched vendor archives or extracted binary members."""
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Unexpected SHA-256: {description}")
    return data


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
    parser.add_argument("--wheel", type=Path, required=True)
    parser.add_argument("--sdist", type=Path, required=True)
    parser.add_argument("--python-zip", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--archive-output", type=Path)
    args = parser.parse_args()
    build_bundle(
        VARIANTS[args.mo2_version],
        args.wheel,
        args.python_zip,
        args.output,
        sdist=args.sdist,
        archive_output=args.archive_output,
    )
    print(f"Verified local WebEngine inputs: {args.output}")


if __name__ == "__main__":
    main()
