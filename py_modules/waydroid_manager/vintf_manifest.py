"""Drop the OMX codec HAL from a vendor manifest using the host Python's XML support."""

from pathlib import Path
import sys
import xml.etree.ElementTree as ET

HAL = "android.hardware.media.omx"


def strip(path: Path) -> bytes:
    """Return the manifest without the OMX HAL, or nothing when it does not declare one."""
    root = ET.fromstring(path.read_bytes())
    declared = [hal for hal in root.findall("hal") if hal.findtext("name") == HAL]
    for hal in declared:
        root.remove(hal)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True) if declared else b""


if __name__ == "__main__":
    sys.stdout.buffer.write(strip(Path(sys.argv[1])))
