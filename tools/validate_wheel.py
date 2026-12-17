"""Audit ZIP contents and RECORD without importing or installing the package."""

import base64
import csv
import hashlib
import io
import sys
from pathlib import Path
from zipfile import ZipFile

if __package__:
    from .assemble import DISALLOWED, MODULES
else:
    from assemble import DISALLOWED, MODULES


def check(path):
    if not __debug__:
        raise RuntimeError("Validation requires assertions")
    with ZipFile(path) as whl:
        files = set(whl.namelist())
        assert len(files) == len(whl.namelist()), "duplicate wheel members"
        (meta,) = [
            s for s in files if s.startswith("bank_model-") and s.endswith(".dist-info/METADATA")
        ]
        assert b"Requires-Dist:" not in whl.read(meta)
        prefix = "bankml/_runtime/"
        assert "bankml/__init__.pyc" in files
        assert {n for n in files if n.startswith("bankml/") and not n.startswith(prefix)} == {
            "bankml/__init__.pyc",
            "bankml/_inventory.tsv",
        }
        sealed = {
            Path(n).stem for n in files if n.startswith(prefix + "_bankml/") and n.endswith(".bme")
        }
        assert sealed == MODULES
        assert {name for name in files if name.startswith(prefix + "_bankml/")} == {
            prefix + "_bankml/" + name + ".bme" for name in MODULES
        }
        assert b"Name: bank-model\n" in whl.read(meta)
        assert not any(n.endswith((".key", ".pem", ".license", "/issue.py")) for n in files)
        assert any(n.startswith(prefix + "_cffi_backend.") and n.endswith(".so") for n in files)
        for member in (
            "_bankml_loader.so",
            "cryptography/__init__.py",
            "typing_extensions.py",
            "libgomp.so.1",
            "numpy/__init__.py",
            "pandas/__init__.py",
            "scipy/__init__.py",
            "lightgbm/lib/lib_lightgbm.so",
            "pyarrow/__init__.py",
            "ipywidgets/__init__.py",
        ):
            assert prefix + member in files
        record = meta.replace("METADATA", "RECORD")
        uncompressed = 0
        scripts = 0
        for name, sha, size in csv.reader(io.StringIO(whl.read(record).decode())):
            files.remove(name)
            if name == record:
                continue
            content = whl.read(name)
            assert int(size) == len(content)
            digest = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).decode().rstrip("=")
            assert sha == "sha256=" + digest, name
            if name.startswith(prefix):
                uncompressed += len(content)
            if name != "bankml/__init__.pyc":
                assert not name.endswith((".sh", ".bat", ".ps1", ".exe", ".pth", ".pyc"))
            if name.endswith(".py"):
                scripts += 1
                assert not DISALLOWED.search(content), name
        assert not files
    print(
        f"{path.name}: {len(sealed)} encrypted modules, {scripts} dependency sources, {uncompressed / 2**20:.2f} MiB of embedded files"
    )


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("Expected a wheel path")
    for item in sys.argv[1:]:
        check(Path(item))
