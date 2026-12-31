"""Prepare local binding-only WebEngine inputs from verified vendor archives."""

import argparse
import hashlib
import io
import json
import tarfile
import zipfile
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class RuntimeVariant:
    """Exact embedded-host versions and their independently verified inputs."""

    python: str
    qt: str
    pyqt: str
    mo2: str
    webengine: str
    wheel_url: str
    wheel_sha256: str
    sdist_url: str
    sdist_sha256: str
    python_zip_url: str
    python_zip_sha256: str
    bindings: dict[str, str]
    forwarder_sha256: str
    has_v8_snapshot: bool

    @property
    def runtime(self) -> dict[str, str]:
        return {"python": self.python, "qt": self.qt, "pyqt": self.pyqt}


VARIANTS = {
    "2.5.0": RuntimeVariant(
        python="3.11.5",
        qt="6.5.0",
        pyqt="6.5.3.dev2309101249",
        mo2="2.5.0",
        webengine="6.5.0",
        wheel_url=(
            "https://files.pythonhosted.org/packages/91/c1/"
            "367769944898b0bcce5fb3e405f1a167f7889420540d1b63a30a917f905b/"
            "PyQt6_WebEngine-6.5.0-cp37-abi3-win_amd64.whl"
        ),
        wheel_sha256="83a7e97a518d4001fb6c22e26a71e28d6d3b38c40ee0cbe21abfa46982b203d3",
        sdist_url=(
            "https://files.pythonhosted.org/packages/8d/dd/"
            "90d73f7b51f5bdc733341e317a9ac1f0d8fdf61d6c793061d429ae86e28f/"
            "PyQt6_WebEngine-6.5.0.tar.gz"
        ),
        sdist_sha256="8ba9db56c4c181a2a2fab1673ca35e5b63dc69113f085027ddc43c710b6d6ee9",
        python_zip_url="https://www.python.org/ftp/python/3.11.5/python-3.11.5-embed-amd64.zip",
        python_zip_sha256="d82391a2e51c3684987c61f6b7cedbff3ce9fbe2e39cd948d32b0da866544b17",
        bindings={
            "QtWebEngineCore.pyd": "899c00876776621418ae458ec31c47486500f389ba008c9affbd76775794737a",
            "QtWebEngineWidgets.pyd": "beeca278a3cce44fa09e2045318422b57a2f487079e3219759f2b2c918e186af",
        },
        forwarder_sha256="803ba8242b409080df166320c05a4402aab6dd30e31c4389871f4b68ca1ad423",
        has_v8_snapshot=False,
    ),
    "2.5.2": RuntimeVariant(
        python="3.12.3",
        qt="6.7.1",
        pyqt="6.7.1",
        mo2="2.5.2",
        webengine="6.7.0",
        wheel_url=(
            "https://files.pythonhosted.org/packages/f9/28/"
            "495a8908b7d27cea17c9e1a3257e6165f90b793543a8e4787d70e57731fe/"
            "PyQt6_WebEngine-6.7.0-cp38-abi3-win_amd64.whl"
        ),
        wheel_sha256="e79191e626303b11ae9a3ee98e70160f50bc90a9c4df92df17bade8290e139e8",
        sdist_url=(
            "https://files.pythonhosted.org/packages/87/88/"
            "230ec599944edf941f4cca8d1439e3a9c8c546715434eee05dce7ff032ed/"
            "PyQt6_WebEngine-6.7.0.tar.gz"
        ),
        sdist_sha256="68edc7adb6d9e275f5de956881e79cca0d71fad439abeaa10d823bff5ac55001",
        python_zip_url="https://www.python.org/ftp/python/3.12.3/python-3.12.3-embed-amd64.zip",
        python_zip_sha256="38b265fc0612027a126ae54d2485101f041b61893e41ef4f421dee6ac618a99e",
        bindings={
            "QtWebEngineCore.pyd": "1ed902bf626de208592e10eb27a0f4e71d8d82d471d995b2369f91a1b1dc2d5c",
            "QtWebEngineWidgets.pyd": "5611a1044a07d1cb12c05d515b1eddc0f16d9fca0066aee2f12a49579f81b146",
        },
        forwarder_sha256="d2e348e615a5d3b08b0bac29b91f79b32f0c1d0be48976450042462466b51123",
        has_v8_snapshot=True,
    ),
}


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
