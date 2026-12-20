"""Verify the outer wheel and both decompressed routes without importing any payload."""

import ast
import base64
import csv
import hashlib
import io
import lzma
import re
import sys
from collections import defaultdict
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

from elftools.elf.elffile import ELFFile

if __package__:
    from .assemble import DISALLOWED, MODULES
else:
    from assemble import DISALLOWED, MODULES


def sha(data):
    return hashlib.sha256(data).hexdigest()


def check(path):
    if not __debug__:
        raise RuntimeError("Wheel validation requires assertions")
    match = re.fullmatch(
        r"bank_model-(\d+\.\d+\.\d+)-py3-none-manylinux_2_17_(?P<arch>aarch64|x86_64)"
        r"\.manylinux2014_(?P=arch)\.whl",
        path.name,
    )
    assert match, path.name
    version, arch = match.groups()
    info = f"bank_model-{version}.dist-info/"
    with ZipFile(path) as whl:
        files = set(whl.namelist())
        assert len(files) == len(whl.namelist())
        meta = whl.read(info + "METADATA")
        assert b"Requires-Dist:" not in meta and b"Requires-Python: >=3.6,<3.16\n" in meta
        assert f"Version: {version}\n".encode() in meta and b"Name: bank-model\n" in meta
        wheel = whl.read(info + "WHEEL").decode("ascii").splitlines()
        assert [line for line in wheel if line.startswith("Tag:")] == [
            f"Tag: py3-none-manylinux_2_17_{arch}",
            f"Tag: py3-none-manylinux2014_{arch}",
        ]
        stub = whl.read("bankml/__init__.py")
        assert not DISALLOWED.search(stub)
        ast.parse(stub.decode(), feature_version=(3, 6))
        manifest = whl.read("bankml/table.tsv")
        assert f"STAMP='{sha(manifest)}'".encode() in stub
        assert f"ARCH='{arch}'".encode() in stub
        assert f"__version__='{version}'".encode() in stub
        groups = {}
        index = []
        destinations = defaultdict(list)
        routes = {"native": set(), "embedded": set()}
        cpp = {}
        for line in manifest.decode().splitlines():
            row = line.split("\t")
            if row[0] == "D":
                decoder = whl.read("bankml/decoder.so")
                assert sha(decoder) == row[1]
                assert int.from_bytes(decoder[18:20], "little") == (
                    183 if arch == "aarch64" else 62
                )
            elif row[0] == "G":
                assert row[1] not in groups and re.fullmatch("[a-z-]+", row[1])
                groups[row[1]] = row[2]
            elif row[0] == "F":
                assert row[1] in groups and 0 <= int(row[3]) <= 512 << 20
                index.append((row[1], row[2], int(row[3])))
            else:
                route, num, name = row
                member = PurePosixPath(name)
                assert not member.is_absolute() and ".." not in member.parts and "\\" not in name
                assert member.as_posix() == name and member.suffix not in {
                    ".key",
                    ".pem",
                    ".license",
                    ".sh",
                    ".exe",
                    ".ps1",
                    ".bat",
                    ".pyc",
                    ".pth",
                }
                assert 0 <= int(num) < len(index) and member.name != "issue.py"
                if name == "lib/libstdc++.so.6":
                    cpp[route] = int(num)
                destinations[int(num)].append(name)
                for key in routes if route == "all" else [route]:
                    assert name not in routes[key]
                    routes[key].add(name)
        assert set(destinations) == set(range(len(index)))
        assert cpp.keys() == {"native", "embedded"} and cpp["native"] != cpp["embedded"]
        for group, sig in groups.items():
            raw = whl.read("bankml/" + group + ".xz")
            assert sha(raw) == sig
            with lzma.LZMAFile(io.BytesIO(raw)) as stream:
                for pos, (key, h, n) in enumerate(index):
                    if key != group:
                        continue
                    block = stream.read(n)
                    assert len(block) == n and sha(block) == h
                    if pos == cpp["embedded"]:
                        assert b"libbmlcpp.so.6" in block
                    if block.startswith(b"\x7fELF") and b"libbmlcpp.so.6" in block:
                        elf = ELFFile(io.BytesIO(block))
                        syms = elf.get_section_by_name(".dynsym")
                        # STB_GNU_UNIQUE would share locale state with host libstdc++.
                        assert all(x >> 4 != 10 for x in syms.data()[4 :: syms["sh_entsize"]])
                    for name in destinations[pos]:
                        if name.endswith(".py"):
                            assert not DISALLOWED.search(block), name
                        if name.endswith(".bme"):
                            assert n > 28
                        if block.startswith(b"\x7fELF"):
                            assert int.from_bytes(block[18:20], "little") == (
                                183 if arch == "aarch64" else 62
                            ), name
                assert not stream.read(1)
        for route, paths in routes.items():
            assert {s for s in paths if s.startswith("deps/_bankml/")} == {
                f"deps/_bankml/{n}.bme" for n in MODULES
            }
            assert {
                "deps/_bankml_loader.so",
                "lib/libgomp.so.1",
                "widgets/ipywidgets/__init__.py",
                "legacy/ipywidgets/__init__.py",
                "deps/cryptography/__init__.py",
                "deps/xgboost/lib/libxgboost.so",
            } <= paths
            if route == "embedded":
                assert {
                    "lib/libbankml310.so.1",
                    "bridge.so",
                    "lib/python3.10/encodings/__init__.py",
                    "deps/bankml/__init__.py",
                    "deps/lightgbm/lib/lib_lightgbm.so",
                    "deps/pandas/__init__.py",
                    "deps/numpy/__init__.py",
                    "deps/scipy/__init__.py",
                    "deps/pyarrow/__init__.py",
                } <= paths
            else:
                assert "bridge.so" not in paths and "lib/libbankml310.so.1" not in paths
                for minor in range(10, 14):
                    assert any(s.startswith(f"deps/_cffi_backend.cpython-3{minor}-") for s in paths)
        assert files == {
            "bankml/decoder.so",
            "bankml/table.tsv",
            "bankml/__init__.py",
            *(f"bankml/{g}.xz" for g in groups),
            *(info + s for s in ("METADATA", "WHEEL", "THIRD_PARTY.txt", "RECORD")),
        }
        for name, digest, size in csv.reader(io.StringIO(whl.read(info + "RECORD").decode())):
            files.remove(name)
            if name == info + "RECORD":
                continue
            content = whl.read(name)
            assert int(size) == len(content)
            hashed = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).decode().rstrip("=")
            assert digest == "sha256=" + hashed
        assert not files
    print(f"{path.name} verified, {len(MODULES)} sealed modules, {len(index)} unique files")


if __name__ == "__main__":
    if not sys.argv[1:]:
        raise SystemExit("Provide one or more wheel paths")
    for item in sys.argv[1:]:
        check(Path(item))
