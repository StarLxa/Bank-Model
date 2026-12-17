"""Create a platform-specific runtime wheel from hash-locked upstream binaries."""

import argparse
import ast
import base64
import csv
import hashlib
import importlib.util
import io
import re
import shutil
import sys
import tarfile
import tempfile
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import zstandard

HERE = Path(__file__).resolve().parent
ABI = "cp310"
RUNTIME = "bankml/_runtime/"
PACKAGE = "bank_model"
SKIP = (
    "cffi/",  # Only the native _cffi_backend is needed by the runtime.
    "numpy/distutils/",
    "numpy/f2py/",
    "numpy/_pyinstaller/",
    "numpy/doc/",
    "pandas/io/clipboard/",
    "pandas/_version.py",
    "dateutil/zoneinfo/rebuild.py",
    "scipy/special/_precompute/",
    "pandas.libs/",
    "pyarrow/include/",
)
FUNCTIONS = {
    "numpy/testing/_private/utils.py": {"check_support_sve": "return False"},
    "numpy/testing/_private/extbuild.py": {
        "build": "raise NotImplementedError('No compiler in Bank-Model')"
    },
    "scipy/_lib/_testutils.py": {
        "_test_cython_extension": "raise NotImplementedError('No compiler in Bank-Model')"
    },
    "pyarrow/__init__.py": {
        "_has_pkg_config": "return False",
        "_read_pkg_config_variable": "raise NotImplementedError('No build tools in Bank-Model')",
    },
    "pandas/_config/localization.py": {"get_locales": "return []"},
}
DISALLOWED = re.compile(
    rb"\bsubprocess\b|\bos\.(system|popen|startfile|fork|spawn\w*|exec\w*)\s*\(|\b(?:from|import)\s+(multiprocessing|webbrowser|pty|pip|ensurepip)\b"
)


def specialize(path, raw):
    """Remove unsupported developer and external-command functionality at build time."""
    if path not in FUNCTIONS and path not in (
        "six.py",
        "lightgbm/compat.py",
        "scipy/_lib/_util.py",
    ):
        return raw
    text = raw.decode("utf-8")
    lines = text.splitlines(keepends=True)
    replacements = []
    for node in ast.walk(ast.parse(text)):
        if isinstance(node, ast.FunctionDef) and node.name in FUNCTIONS.get(path, {}):
            replacements.append(
                (
                    node.body[0].lineno - 1,
                    node.end_lineno,
                    " " * (node.col_offset + 4) + FUNCTIONS[path][node.name] + "\n",
                )
            )
        if (
            path == "scipy/_lib/_util.py"
            and isinstance(node, ast.If)
            and ast.unparse(node.test) == "callable(pool)"
        ):
            replacements.append(
                (
                    node.orelse[0].lineno - 1,
                    node.end_lineno,
                    '            if int(pool) != 1:\n                raise NotImplementedError("Process pools disabled in Bank-Model")\n',
                )
            )
    if len(replacements) != len(FUNCTIONS.get(path, {})) + int(path == "scipy/_lib/_util.py"):
        raise RuntimeError(f"Unexpected upstream function definitions in {path}")
    for start, end, body in sorted(replacements, reverse=True):
        lines[start:end] = [body]
    text = "".join(lines)
    text = text.replace("\nimport subprocess\n", "\n")
    if path == "six.py":
        text = text.replace('    MovedAttribute("getoutput", "commands", "subprocess"),\n', "")
    if path == "lightgbm/compat.py":
        text = text.replace("from multiprocessing import cpu_count", "from os import cpu_count")
    text += """

# Bank-Model restricted runtime: external command/build helpers disabled.
"""
    ast.parse(text)
    return text.encode()


def include_dependency(name):
    p = PurePosixPath(name)
    if not p.parts or p.is_absolute() or ".." in p.parts or "\\" in name:
        raise ValueError(name)
    if any(key in p.name.upper() for key in ["LICENSE", "COPYING", "NOTICE"]):
        return True
    if p.suffix in {".pyc", ".pyo", ".sh", ".bat", ".ps1", ".pth", ".pyx", ".pxd", ".pxi", ".pyi"}:
        return False
    if name.startswith(SKIP) or {"tests", "test", "__pycache__"}.intersection(p.parts):
        return False
    if p.name == "conftest.py" or p.name.startswith("test_") or p.name == "RECORD":
        return False
    if ".cpython-" in p.name and ".cpython-310-" not in p.name:
        return False
    return "-linux-musl" not in p.name


@contextmanager
def new_file(path):
    # Publish only complete outputs, never replace a previous artifact.
    with tempfile.TemporaryDirectory(dir=path.parent) as scratch:
        temp = Path(scratch) / "part"
        yield temp
        path.hardlink_to(temp)


def fetch(arch, cache, local_only):
    items = []
    cache.mkdir(parents=True, exist_ok=True)
    for line in (HERE / "sources.lock").read_text().splitlines():
        sha, url = line.split()
        name = url.rsplit("/", 1)[-1]
        if name.endswith(".whl") and "-any.whl" not in name and arch not in name:
            continue
        if name.endswith(".conda") and ("/linux-64/" in url) != (arch == "x86_64"):
            continue
        path = cache / name
        if not path.exists() and not local_only:
            with new_file(path) as temp:
                with urlopen(url, timeout=90) as response, temp.open("xb") as out:
                    shutil.copyfileobj(response, out)
                if hashlib.sha256(temp.read_bytes()).hexdigest() != sha:
                    raise ValueError(f"Corrupt download {name}")
        if hashlib.sha256(path.read_bytes()).hexdigest() != sha:
            raise ValueError(f"Checksum mismatch {name}")
        items.append((path, line))
    return items


def openmp(path):
    with ZipFile(path) as package:
        for part in package.namelist():
            if not part.startswith("pkg-") or not part.endswith(".tar.zst"):
                continue
            with (
                zstandard.ZstdDecompressor().stream_reader(package.open(part)) as stream,
                tarfile.open(fileobj=stream, mode="r|") as archive,
            ):
                for item in archive:
                    if item.name == "lib/libgomp.so.1.0.0":
                        yield "libgomp.so.1", archive.extractfile(item).read()
                    if item.name.endswith("RUNTIME.LIBRARY.EXCEPTION.gomp_copy"):
                        yield "libgomp.LICENSE.EXCEPTION", archive.extractfile(item).read()


ARCHES = ("aarch64", "x86_64")
MODULES = frozenset(
    [
        "_entry",
        "_license_format",
        "_public",
        "controls",
        "core",
        "data",
        "environment",
        "jobs",
        "license",
        "metrics",
        "notebook",
        "panels",
        "portal",
        "storage",
        "workspace",
    ]
)
ENTRY = "bootstrap.bin"
LOADER = "_bankml_loader.so"
MARKER = b"BANKML_INVENTORY_SHA256".ljust(64, b"_")
PAYLOAD = frozenset({ENTRY, LOADER} | {f"_bankml/{name}.bme" for name in MODULES})


def locked_versions(arch):
    versions = {}
    for line in (HERE / "sources.lock").read_text().splitlines():
        name = line.rsplit("/", 1)[-1]
        if arch in name and name.endswith(".whl"):
            key, version = name.split("-")[:2]
            if key in ("numpy", "pandas", "scipy", "lightgbm", "pyarrow"):
                versions[key] = version
    if len(versions) != 5:
        raise ValueError("Missing target versions")
    return versions


def check_payload(arch, files):
    if arch not in ARCHES or set(files) != PAYLOAD:
        raise ValueError("Unrecognized payload or architecture")
    loader = files[LOADER]
    machine = {"x86_64": 62, "aarch64": 183}[arch]
    if loader[:6] != b"\x7fELF\x02\x01" or int.from_bytes(loader[18:20], "little") != machine:
        raise ValueError("Wrong loader architecture")
    stub = files[ENTRY]
    if stub[:4] != importlib.util.MAGIC_NUMBER or stub.count(MARKER) != 1:
        raise ValueError("Invalid CPython import entry")
    if any(len(files[f"_bankml/{name}.bme"]) <= 28 for name in MODULES):
        raise ValueError("Truncated encrypted module")


def checksums(files, version):
    records = {**files, "VERSION": (version + "\n").encode()}
    for file in ("sources.lock", "assemble.py", "validate_wheel.py"):
        records["tools/" + file] = (HERE / file).read_bytes()
    return "".join(
        f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name, data in sorted(records.items())
    )


def read_payload(folder, arch):
    names = set()
    for p in folder.rglob("*"):
        if p.is_symlink() or (p.is_dir() and p != folder / "_bankml"):
            raise ValueError("Unexpected path in payload")
        if p.is_file():
            names.add(p.relative_to(folder).as_posix())
    if folder.is_symlink() or names != PAYLOAD | {"VERSION", "SHA256SUMS"}:
        raise ValueError("Unexpected protected package contents")
    version = (folder / "VERSION").read_text().strip()
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("Invalid release version")
    files = {name: (folder / name).read_bytes() for name in sorted(PAYLOAD)}
    if checksums(files, version) != (folder / "SHA256SUMS").read_text():
        raise ValueError("Protected payload, lock, or assembly tool mismatch")
    check_payload(arch, files)
    return version, files


def assemble(arch, cache, out, local_only, version, protected):
    if sys.implementation.name != "cpython" or sys.version_info[:2] != (3, 10):
        raise RuntimeError("CPython 3.10 is required")
    check_payload(arch, protected)
    tag = f"{ABI}-{ABI}-manylinux_2_28_{arch}"
    info = f"{PACKAGE}-{version}.dist-info"
    artifacts = fetch(arch, cache, local_only)
    out.mkdir(parents=True, exist_ok=True)
    dest = out / f"{PACKAGE}-{version}-{tag}.whl"
    record = io.StringIO(newline="")
    writer = csv.writer(record, lineterminator="\n")
    sources = []
    versions = {}
    manifest = []
    changed = []
    seen = set()
    with new_file(dest) as temp, ZipFile(temp, "x") as archive:

        def put(name, content):
            if name in seen:
                raise ValueError(f"Duplicate file {name}")
            seen.add(name)
            if name.endswith(".py") and DISALLOWED.search(content):
                raise ValueError(
                    "External command helper in " + name + " " + str(DISALLOWED.search(content)[0])
                )
            entry = ZipInfo(name, (2026, 1, 1, 0, 0, 0))
            entry.compress_type = ZIP_DEFLATED
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, content, compresslevel=5)
            digest = hashlib.sha256(content)
            encoded = base64.urlsafe_b64encode(digest.digest()).decode().rstrip("=")
            writer.writerow([name, "sha256=" + encoded, len(content)])
            if name.startswith(RUNTIME):
                manifest.append(f"{digest.hexdigest()}\t{len(content)}\t{name[len(RUNTIME) :]}\n")

        for path, origin in artifacts:
            sources.append(origin)
            if path.suffix == ".conda":
                for key, data in openmp(path):
                    put(RUNTIME + key, data)
                continue
            if path.suffix == ".txt":
                put(RUNTIME + "libgomp.COPYING3", path.read_bytes())
                continue
            package, dependency_version = path.name.split("-")[:2]
            if package in ("numpy", "pandas", "scipy", "lightgbm", "pyarrow"):
                versions[package] = dependency_version
            with ZipFile(path) as packagefile:
                for filename in sorted(packagefile.namelist()):
                    if filename.endswith("/") or not include_dependency(filename):
                        continue
                    payload = packagefile.read(filename)
                    transformed = specialize(filename, payload)
                    if transformed != payload:
                        changed.append(filename)
                    put(RUNTIME + filename, transformed)

        if versions != locked_versions(arch) or not all(
            RUNTIME + k in seen
            for k in (
                "libgomp.so.1",
                "libgomp.LICENSE.EXCEPTION",
                "comm/__init__.py",
                "ipywidgets/__init__.py",
                "pandas/_version_meson.py",
                "lightgbm/lib/lib_lightgbm.so",
            )
        ):
            raise ValueError("Incomplete lock or dependency set")

        for name in sorted(PAYLOAD - {ENTRY}):
            put(RUNTIME + name, protected[name])
        index = "".join(manifest).encode()
        ident = hashlib.sha256(index).hexdigest()
        put("bankml/_inventory.tsv", index)
        put("bankml/__init__.pyc", protected[ENTRY].replace(MARKER, ident.encode("ascii")))
        notice = (
            "Bank-Model restricted notebook runtime.\n"
            "Original notices and licenses are included with each dependency.\n"
            "Excludes tests, compilers, SDKs, clipboard tools, development utilities and cffi build helpers.\n"
            "Non-modeling process, external-command and development helpers are disabled in these files:\n"
            + "\n".join(changed)
            + "\n\nOpenMP runtime: GCC libgomp 14.4.0, from conda-forge.\n"
            "https://gcc.gnu.org/releases.html\nhttps://github.com/conda-forge/ctng-compilers-feedstock\n"
            "Upstream sources with SHA-256:\n" + "\n".join(sources) + "\n"
        )
        put(info + "/THIRD_PARTY.txt", notice.encode())
        put(
            info + "/METADATA",
            (
                f"Metadata-Version: 2.1\nName: bank-model\nVersion: {version}\n"
                "Summary: Bank-Model offline Jupyter runtime\nRequires-Python: ==3.10.*\n\n"
            ).encode(),
        )
        put(
            info + "/WHEEL",
            (
                f"Wheel-Version: 1.0\nGenerator: bankml-offline\nRoot-Is-Purelib: false\nTag: {tag}\n"
            ).encode(),
        )
        writer.writerow([info + "/RECORD", "", ""])
        archive.writestr(
            ZipInfo(info + "/RECORD", (2026, 1, 1, 0, 0, 0)), record.getvalue().encode()
        )
    print(dest, dest.stat().st_size, hashlib.sha256(dest.read_bytes()).hexdigest())
    return dest


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--arch", choices=ARCHES, required=True)
    parser.add_argument("--payload", type=Path, required=True)
    parser.add_argument("--cache", type=Path, default=Path("build/upstream"))
    parser.add_argument("--out", type=Path, default=Path("dist"))
    parser.add_argument("--local-only", action="store_true")
    opt = parser.parse_args()
    release, modules = read_payload(opt.payload, opt.arch)
    assemble(opt.arch, opt.cache, opt.out, opt.local_only, release, modules)
