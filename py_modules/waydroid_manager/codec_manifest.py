"""Stop Android from waiting forever for an OMX codec service the image does not ship."""

import configparser
import logging
from pathlib import Path
import subprocess

from .image_files import extract
from .proc import clean_env

MANIFEST = "vendor/etc/vintf/manifest.xml"
SERVICE = "android.hardware.media.omx@1.0-service"
SERVICES = (("vendor.img", f"/bin/hw/{SERVICE}"), ("system.img", f"/system/bin/hw/{SERVICE}"))


def codec_files(config: Path, directory: Path, run) -> dict[str, Path]:
    """Build a vendor manifest without the OMX HAL when the image declares it but has no service.

    Without it, the codec list never answers, so MediaProvider never starts and
    Android's emulated storage stays unmounted. Failures leave the image untouched.
    """
    try:
        for image, path in SERVICES:
            if extract(config, image, (path,), directory / f"service-{image}", run, missing_ok=True).is_file():
                return {}
        source = extract(config, "vendor.img", ("/etc/vintf/manifest.xml",), directory / "manifest-source.xml",
                         run, missing_ok=True)
        if not source.is_file():
            return {}
        # Decky's bundled Python does not include ElementTree.
        patched = subprocess.check_output(["/usr/bin/python3", "-I", str(Path(__file__).with_name("vintf_manifest.py")),
                                           str(source)], env=clean_env(), timeout=5)
        if not patched:
            return {}
        target = directory / "manifest.xml"
        target.write_bytes(patched)
        return {MANIFEST: target}
    except (OSError, RuntimeError, configparser.Error, subprocess.SubprocessError) as error:
        logging.getLogger(__name__).warning("Codec manifest fix unavailable: %s", error)
        return {}
