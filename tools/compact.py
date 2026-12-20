"""Linux-only release builder. No build tool is copied into the customer runtime."""

import ast
import base64
import csv
import hashlib
import io
import lzma
import re
import subprocess
import tarfile
import tempfile
import zipfile
from collections import defaultdict
from pathlib import Path

import zstandard
from elftools.elf.elffile import ELFFile


def digest(data):
    return hashlib.sha256(data).hexdigest()


def _mapped(elf):
    sections = sorted(
        (
            s.name,
            s["sh_type"],
            s["sh_addr"],
            s["sh_size"],
            s["sh_flags"],
            digest(s.data()) if s["sh_type"] != "SHT_NOBITS" else "",
        )
        for s in elf.iter_sections()
        if s["sh_flags"] & 2
    )
    segments = [
        (
            p["p_type"],
            p["p_vaddr"],
            p["p_offset"] % max(1, p["p_align"]),
            p["p_align"],
            p["p_flags"],
            p["p_memsz"],
            p["p_filesz"],
        )
        for p in elf.iter_segments()
    ]
    return sections, segments


def _library(raw, changes=()):
    if not raw.startswith(b"\x7fELF"):
        return raw
    with tempfile.TemporaryDirectory() as tmp:
        before = Path(tmp) / "input.so"
        after = Path(tmp) / "output.so"
        before.write_bytes(raw)
        if changes:
            subprocess.run(["patchelf", *changes, str(before)], check=True)
            raw = before.read_bytes()
        elf = ELFFile(io.BytesIO(raw))
        if elf.get_section_by_name(".symtab") or elf.get_section_by_name(".debug_info"):
            subprocess.run(
                ["llvm-objcopy", "--strip-unneeded", str(before), str(after)], check=True
            )
            trimmed = after.read_bytes()
            if len(trimmed) + 4096 < len(raw) and _mapped(elf) == _mapped(
                ELFFile(io.BytesIO(trimmed))
            ):
                return trimmed
    return raw


PYLIB = "libbankml310.so.1"


def _rename(name):
    return name.replace("libarrow", "libbml_arrow").replace("libparquet", "libbml_parquet")


def _local_cpp_state(data):
    """Keep C++ locale facets and Arrow singletons private to this runtime.

    STB_GNU_UNIQUE bypasses RTLD_LOCAL even with a private SONAME. Match
    -fno-gnu-unique to avoid sharing objects with a different C++ runtime.
    """
    elf = ELFFile(io.BytesIO(data))
    symbols = elf.get_section_by_name(".dynsym")
    if elf.elfclass != 64 or not elf.little_endian or symbols["sh_entsize"] != 24:
        raise ValueError("Expected ELF64 C++ library")
    result = bytearray(data)
    start = symbols["sh_offset"]
    for off in range(start, start + symbols["sh_size"], 24):
        info = result[off + 4]  # Elf64_Sym.st_info
        if info >> 4 == 10:  # STB_GNU_UNIQUE
            result[off + 4] = (2 << 4) | (info & 15)  # STB_WEAK
    return bytes(result)


def _private_cpp(data):
    """Rename the SONAME, DT_NEEDED and version references together.

    Jupyter (e.g. pyzmq) can already hold an older C++ runtime. Equal-length
    strings keep all symbol/version offsets unchanged in the ELF string table.
    """
    old, new = b"libstdc++.so.6\0", b"libbmlcpp.so.6\0"
    if not data.startswith(b"\x7fELF") or old not in data:
        return data
    table = ELFFile(io.BytesIO(data)).get_section_by_name(".dynstr")
    if table is None or old not in table.data():
        return data
    start = table["sh_offset"]
    end = start + table["sh_size"]
    assert len(old) == len(new)
    return _local_cpp_state(data[:start] + data[start:end].replace(old, new) + data[end:])


def _embedded(name, raw):
    # RTLD_DEEPBIND needs a direct dependency on our private libpython. The
    # host may already have CPython and a different Arrow in the same process.
    if name == "lightgbm/libpath.py":
        # ctypes does not inherit the CPython extension loader flags.
        before = b"ctypes.cdll.LoadLibrary(_find_lib_path()[0])"
        after = b"ctypes.CDLL(_find_lib_path()[0], mode=os.RTLD_NOW | os.RTLD_DEEPBIND)"
        if raw.count(before) != 1:
            raise ValueError("Unexpected LightGBM loader")
        raw = raw.replace(b"import ctypes\n", b"import ctypes\nimport os\n").replace(before, after)
    changes = []
    if any(t in name for t in ("cpython-310", "abi3", "libarrow_python", "_bankml_loader")):
        changes.extend(["--add-needed", PYLIB])
    if name.startswith("pyarrow/") and raw.startswith(b"\x7fELF"):
        for key in sorted(set(re.findall(rb"lib(?:arrow|parquet)[a-z_]*[.]so[.]2000", raw))):
            key = key.decode()
            if Path(name).name.split(".so")[0] == key.split(".so")[0]:
                changes.extend(["--set-soname", _rename(key)])
            else:
                changes.extend(["--replace-needed", key, _rename(key)])
    return _private_cpp(_library(raw, changes))


def _conda(path):
    with zipfile.ZipFile(path) as z:
        for part in z.namelist():
            if not part.endswith(".tar.zst"):
                continue
            with (
                zstandard.ZstdDecompressor().stream_reader(z.open(part)) as stream,
                tarfile.open(fileobj=stream, mode="r|") as archive,
            ):
                for m in archive:
                    if not m.isfile():
                        continue
                    fn = Path(m.name).name
                    if m.name.startswith("info/licenses/") or fn.endswith("EXCEPTION.gomp_copy"):
                        yield "notices/" + path.stem + "/" + m.name, archive.extractfile(m).read()
                    elif m.name.startswith("lib/") and re.fullmatch(
                        r"lib(gomp|gcc_s|stdc\+\+|z|OpenCL|boost_filesystem|_lightgbm)\.so(?:\.\d+)*",
                        fn,
                    ):
                        dest = fn.split(".so")[0] + ".so"
                        suffix = {
                            "libgomp.so": ".1",
                            "libgcc_s.so": ".1",
                            "libstdc++.so": ".6",
                            "libz.so": ".1",
                            "libOpenCL.so": ".1",
                            "libboost_filesystem.so": ".1.90.0",
                        }.get(dest, "")
                        yield "lib/" + dest + suffix, archive.extractfile(m).read()


def _stdlib(a, name, data):
    """Keep computational Python. Remove process helpers from the private stdlib."""
    if name.split("/")[0] in {
        "venv",
        "tkinter",
        "idlelib",
        "ensurepip",
        "test",
        "tests",
        "turtledemo",
        "site-packages",
        "distutils",
        "multiprocessing",
        "lib2to3",
        "asyncio",
        "wsgiref",
        "pydoc_data",
        "turtle.py",
        "_bootsubprocess.py",
        "subprocess.py",
        "webbrowser.py",
        "_aix_support.py",
        "pipes.py",
        "_osx_support.py",
        "imaplib.py",
        "pty.py",
        "antigravity.py",
        "mailcap.py",
    } or name in {"concurrent/futures/process.py", "ctypes/_aix.py", "http/server.py"}:
        return None
    if not name.endswith(".py") or not a.DISALLOWED.search(data):
        return data
    if name == "_compat_pickle.py":
        data = data.replace(b"    'commands': 'subprocess',", b"")
    tree = ast.parse(data)

    class Trim(ast.NodeTransformer):
        def visit_Import(self, node):
            return None if any(t.name == "subprocess" for t in node.names) else node

        def visit_FunctionDef(self, node):
            if name == "os.py" and node.name.startswith(("spawn", "exec", "_spawn", "_exec")):
                node.body = ast.parse("raise NotImplementedError()").body
            elif a.DISALLOWED.search(ast.unparse(node).encode()):
                body = {
                    "_syscmd_ver": "return system, release, version",
                    "_syscmd_file": "return default",
                    "getpager": "return plainpager",
                    "from_subprocess": "return ''",
                    "popen": "raise NotImplementedError()",
                    "run_cgi": "raise NotImplementedError()",
                    "process_request": "raise NotImplementedError()",
                }
                node.body = ast.parse(body.get(node.name, "return None")).body
            return node

    data = (ast.unparse(Trim().visit(tree)) + "\n").encode()
    compile(data, name, "exec")
    return data


def _stdlib_files(a, path):
    with tarfile.open(path, mode="r|gz") as tar:
        for item in tar:
            if not item.isfile():
                continue
            name = item.name.removeprefix("python/")
            if name == "lib/libpython3.10.so.1.0":
                yield (
                    "lib/" + PYLIB,
                    _library(tar.extractfile(item).read(), ["--set-soname", PYLIB]),
                )
            elif name.startswith("lib/python3.10/") and name.endswith(
                (".py", ".so", ".txt", ".dat")
            ):
                if {"__pycache__", "tests", "test"}.intersection(
                    Path(name).parts
                ) or "_posixsubprocess." in name:
                    continue
                raw = _stdlib(a, name[len("lib/python3.10/") :], tar.extractfile(item).read())
                if raw is not None:
                    yield name, _library(raw)
            elif name.startswith("share/") and "LICENSE" in name.upper():
                yield "notices/python/" + name, tar.extractfile(item).read()


def dependencies(a, items, arch, add):
    binaries = {}
    for path, line in items:
        if path.suffix == ".conda":
            for name, raw in _conda(path):
                if name.startswith("notices/"):
                    add("all", name, raw)
                else:
                    binaries[name] = raw
        elif path.name.startswith("cpython-"):
            for name, raw in _stdlib_files(a, path):
                add("embedded", name, raw)
        elif "xz-embedded" in line:
            with tarfile.open(path) as z:
                for m in z:
                    if m.name.endswith("/COPYING"):
                        add("all", "notices/xz-embedded/COPYING", z.extractfile(m).read())
        elif path.suffix == ".txt":
            add("all", "notices/" + path.name, path.read_bytes())
    if arch == "x86_64":
        replacement = binaries.pop("lib/lib_lightgbm.so")
    required = {"lib/libgomp.so.1", "lib/libstdc++.so.6", "lib/libgcc_s.so.1", "lib/libz.so.1"}
    if arch == "x86_64":
        required.update({"lib/libOpenCL.so.1", "lib/libboost_filesystem.so.1.90.0"})
    if not required.issubset(binaries):
        raise ValueError("Incomplete runtime: " + str(required.difference(binaries)))
    for name, raw in binaries.items():
        data = _library(raw)
        embedded = _private_cpp(data)
        if embedded != data:
            add("native", name, data)
            add("embedded", name, embedded)
        else:
            add("all", name, data)
    for path, _ in items:
        if path.suffix != ".whl":
            continue
        package = path.name.split("-")[0]
        with zipfile.ZipFile(path) as wheel:
            for name in sorted(wheel.namelist()):
                if name.endswith("/") or not a.include_dependency(name):
                    continue
                data = a.specialize(name, wheel.read(name))
                if package in ("ipywidgets", "comm"):
                    prefix = "legacy" if path.name.startswith("ipywidgets-7.") else "widgets"
                    add("all", prefix + "/" + name, data)
                elif package == "xgboost":
                    # CPU manylinux2014 wheels use a vendored OpenMP SONAME.
                    # Both routes must share the existing OpenMP thread budget.
                    if name == "xgboost/lib/libxgboost.so":
                        soname = re.search(rb"libgomp-[0-9a-f]+\.so\.1\.0\.0", data)
                        if not soname:
                            raise ValueError("Unexpected XGBoost OpenMP dependency")
                        data = _library(
                            data, ["--replace-needed", soname[0].decode(), "libgomp.so.1"]
                        )
                        add("native", "deps/" + name, data)
                        add("embedded", "deps/" + name, _private_cpp(data))
                    elif name == "xgboost/core.py":
                        loader = b"ctypes.cdll.LoadLibrary(lib_path)"
                        if data.count(loader) != 1:
                            raise ValueError("Unexpected XGBoost loader")
                        add("native", "deps/" + name, data)
                        add(
                            "embedded",
                            "deps/" + name,
                            data.replace(
                                loader,
                                b"ctypes.CDLL(lib_path, mode=os.RTLD_NOW | os.RTLD_DEEPBIND)",
                            ),
                        )
                    else:
                        add("all", "deps/" + name, data)
                elif package in ("cryptography", "cffi"):
                    versions = re.findall(r"cp(31[0-3])-cp", path.name)
                    if not versions or versions[0] == "310":
                        add("embedded", "deps/" + name, _embedded(name, data))
                    if not versions or versions[0] == "310" or name.endswith(".so"):
                        add("native", "deps/" + name, _library(data))
                else:
                    if name == "lightgbm/lib/lib_lightgbm.so" and arch == "x86_64":
                        data = replacement
                    add("embedded", "deps/" + _rename(name), _embedded(name, data))


def _group(routes, name):
    elf = ".so" in name
    if name.endswith((".bme", "_bankml_loader.so", "bridge.so")):
        return "sealed"
    if (
        name.startswith("lib/libstdc")
        or "native" in routes
        or "all" in routes
        or "cryptography/hazmat/bindings/_rust" in name
    ):
        return "common-elf" if elf else "common-data"
    if not elf:
        return "extra-data"
    if name.startswith("deps/pyarrow/"):
        return "arrow"
    if ("blas" in name or ".libs/" in name) and name.startswith(("deps/numpy", "deps/scipy")):
        return "blas"
    return "numeric" if name.startswith(("deps/numpy", "deps/scipy", "deps/pandas")) else "other"


def _compress(arch, group, block, cache):
    # No secret material in the shared cache. Reuse only byte-for-byte equal streams.
    if group == "sealed":
        return lzma.compress(block, check=lzma.CHECK_CRC32, preset=6)
    target = cache / ("xz-" + arch + "-" + group + "-" + digest(block))
    if target.is_file():
        encoded = target.read_bytes()
        if lzma.decompress(encoded, memlimit=80 << 20) == block:
            return encoded
    opts = ["xz", "--threads=1", "-c", "--check=crc32"]
    if not group.endswith("-data"):
        opts.append("--x86" if arch == "x86_64" else "--arm64")
    params = "lp=2,lc=2,pb=2" if arch == "aarch64" and not group.endswith("-data") else "lc=3,pb=0"
    opts.append("--lzma2=preset=9e,dict=64MiB," + params)
    encoded = subprocess.run(opts, input=block, stdout=subprocess.PIPE, check=True).stdout
    if not target.exists():
        try:
            with target.open("xb") as f:
                f.write(encoded)
        except FileExistsError:
            pass
    return encoded


def wheel_metadata(version, arch):
    # These aliases describe the same glibc 2.17 baseline. pip 19.3–20.2 only
    # recognizes manylinux2014. The filename compresses both platform tags,
    # while the WHEEL metadata must list them separately.
    platforms = (f"manylinux_2_17_{arch}", f"manylinux2014_{arch}")
    filename = f"bank_model-{version}-py3-none-{'.'.join(platforms)}.whl"
    header = "Wheel-Version: 1.0\nGenerator: Bank-Model\nRoot-Is-Purelib: false\n"
    tags = "".join(f"Tag: py3-none-{platform}\n" for platform in platforms)
    return filename, (header + tags).encode("ascii")


def build(a, arch, cache, out, local_only, version, protected):
    items = a.fetch(arch, cache, local_only)
    blobs = {}
    paths = defaultdict(dict)
    routes = defaultdict(set)

    def add(route, name, raw):
        if name.startswith("/") or ".." in Path(name).parts or "\\" in name or "\t" in name:
            raise ValueError("Invalid package path")
        if name.endswith(".py") and a.DISALLOWED.search(raw):
            raise ValueError(f"External command helper in {name}")
        sig = digest(raw)
        if paths[route].setdefault(name, sig) != sig:
            raise ValueError("Conflicting paths: " + name)
        blobs[sig] = raw
        routes[sig].add(route)

    dependencies(a, items, arch, add)
    # The embedded interpreter has its own sys.modules and shares only the
    # already selected folders, never the host module search path.
    header, sep, _ = protected[a.ENTRY].partition(b"# END PATHS")
    if not sep:
        raise ValueError("Missing embedded bootstrap")
    inner = (
        header
        + b"""
sys.setdlopenflags(os.RTLD_NOW | os.RTLD_DEEPBIND)
import _bankml_loader
_bankml_loader.install(Path(__file__).resolve().parents[1])
from ._bridge import exchange
"""
    )
    add("embedded", "deps/bankml/__init__.py", inner)

    for name in sorted(a.PAYLOAD - {a.ENTRY, a.DECODER}):
        raw = protected[name]
        if name == a.BRIDGE:
            add(
                "embedded", name, _library(raw, ["--replace-needed", "libpython3.10.so.1.0", PYLIB])
            )
        elif name == a.LOADER:
            add("embedded", "deps/" + name, _embedded(name, raw))
            add("native", "deps/" + name, raw)
        else:
            add("all", "deps/" + name, raw)
    groups = defaultdict(list)
    for route, entries in paths.items():
        for name, sig in entries.items():
            group = _group(routes[sig], name)
            stem = name.split("/")[-1].split(".cpython")[0].split(".so")[0]
            key = (
                (stem.rsplit("_", 1)[0], len(blobs[sig]), sig)
                if ".so" in name
                else (Path(name).suffix, stem, name)
            )
            groups[group].append((key, sig))
    out.mkdir(parents=True, exist_ok=True)
    filename, wheel_info = wheel_metadata(version, arch)
    dest = out / filename
    meta = f"bank_model-{version}.dist-info/"
    record = io.StringIO()
    writer = csv.writer(record, lineterminator="\n")
    with a.new_file(dest) as temp, zipfile.ZipFile(temp, "x") as whl:

        def put(name, raw):
            whl.writestr(zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0)), raw)
            hashed = base64.urlsafe_b64encode(hashlib.sha256(raw).digest()).rstrip(b"=").decode()
            writer.writerow([name, "sha256=" + hashed, len(raw)])

        table = ["D\t" + digest(protected[a.DECODER])]
        numbers = {}
        for group, entries in sorted(groups.items()):
            index = []
            buf = io.BytesIO()
            for _, sig in sorted(entries):
                if sig in numbers:
                    continue
                numbers[sig] = len(numbers)
                raw = blobs.pop(sig)
                buf.write(raw)
                index.append(f"F\t{group}\t{sig}\t{len(raw)}")
            if not index:
                continue
            packed = _compress(arch, group, buf.getvalue(), cache)
            put("bankml/" + group + ".xz", packed)
            table.extend(["G\t" + group + "\t" + digest(packed), *index])
            print(arch, group, len(packed), flush=True)
        for route, entries in paths.items():
            table.extend(
                f"{route}\t{numbers[sig]}\t{name}" for name, sig in sorted(entries.items())
            )
        raw = ("\n".join(table) + "\n").encode()
        put("bankml/table.tsv", raw)
        put("bankml/decoder.so", protected[a.DECODER])
        put("bankml/__init__.py", protected[a.ENTRY].replace(a.MARKER, digest(raw).encode()))
        put(
            meta + "METADATA",
            (
                f"Metadata-Version: 2.1\nName: bank-model\nVersion: {version}\n"
                "Requires-Python: >=3.6,<3.16\nSummary: Bank-Model offline Jupyter workbench\n\n"
            ).encode(),
        )
        put(meta + "WHEEL", wheel_info)
        put(
            meta + "THIRD_PARTY.txt",
            (
                "Bank-Model runtime sources and SHA-256. Original notices are in runtime/notices and package directories.\n"
                "Development, command and process helpers excluded. Shared libraries relinked for isolation and stripped of non-runtime symbols.\n"
                "PyArrow 20.0.0, LightGBM 4.6.0 (conda-forge CPU library on x86_64), CPython 3.10.22 and XZ Embedded.\n"
                + "\n".join(line for _, line in items)
                + "\n"
            ).encode(),
        )
        writer.writerow([meta + "RECORD", "", ""])
        whl.writestr(
            zipfile.ZipInfo(meta + "RECORD", (2026, 1, 1, 0, 0, 0)), record.getvalue().encode()
        )
    print(dest, dest.stat().st_size, digest(dest.read_bytes()))
    return dest
