"""Verify only release binaries from time-limited read links. Leave the release in draft."""

import hashlib
import http.client
import json
import os
import re
import shutil
import tarfile
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

REPO = "StarLxa/Bank-Model"
TARGETS = {
    "windows": "Windows-x64",
    "x86_64": "Linux-x86_64",
    "aarch64": "Linux-aarch64",
}


def digest(file):
    with file.open("rb") as source:
        return "sha256:" + hashlib.file_digest(source, "sha256").hexdigest()


def inspect(file):
    windows = file.suffix == ".zip"
    folder = file.name.removesuffix(".zip" if windows else ".tar.gz")
    base = folder + ("/resources/" if windows else "/")
    if windows:
        with zipfile.ZipFile(file) as archive:
            assert archive.testzip() is None
            entries = set(archive.namelist())
            exe = (
                "Bank-Model.exe" if folder.startswith("Bank-") else "Datatist-Model.exe"
            )
            assert folder + "/" + exe in entries
            assert base + "app/main.js" in entries
    else:
        with tarfile.open(file) as archive:
            entries = set(archive.getnames())
            assert archive.getmember(folder + "/start.sh").mode & 0o111
            for item in archive.getmembers():
                if item.isfile() and "/appcode/_bankml_loader." in item.name:
                    so = archive.extractfile(item).read()
                    versions = re.findall(rb"GLIBC_2\.(\d+)\x00", so)
                    print(
                        file.name,
                        "loader glibc 2." + str(max(map(int, versions), default=0)),
                    )
    for entry in entries:
        assert entry.split("/")[0] == folder and ".." not in PurePosixPath(entry).parts
        if entry.startswith(base + "appcode/") and entry.endswith(".py"):
            assert entry.endswith("/__init__.py")
        assert not entry.endswith(
            (
                ".sqlite3",
                ".bml",
                ".bmconfig",
                "/smoke.py",
                "/service.key",
                "/check_launch.py",
            )
        )
    for name in (
        "ui/app.js",
        "ui/ui.css",
        "ui/index.html",
        "boot.py",
        "appcode/workbench/server.bme",
        "appcode/workbench/service.bme",
        "appcode/bankml/license.bme",
    ):
        assert base + name in entries
    assert any(
        n.startswith(base + "appcode/_bankml_loader.") and n.endswith((".so", ".pyd"))
        for n in entries
    )
    print("Verified package", file.name, len(entries), digest(file))


def download(root, version, target, descriptor):
    # Only the short-lived, read-only address of this one build artifact is needed.
    link = descriptor["url"]
    url = urlsplit(link)
    assert url.scheme == "https" and url.hostname.endswith(".blob.core.windows.net")
    blob = root / (target + ".zip")
    try:
        with urlopen(link, timeout=120) as response, blob.open("xb") as out:
            shutil.copyfileobj(response, out, 1024**2)
    except (OSError, ValueError, http.client.HTTPException):
        raise RuntimeError("Refresh temporary build links and rerun staging") from None
    assert digest(blob) == descriptor["digest"]
    ext = ".zip" if target == "windows" else ".tar.gz"
    expected = {
        f"{brand}-Model-{version}-{TARGETS[target]}{ext}"
        for brand in ("Bank", "Datatist")
    }
    with zipfile.ZipFile(blob) as archive:
        names = archive.namelist()
        assert len(names) == 2 and set(names) == expected
        for name in names:
            with archive.open(name) as src, (root / name).open("xb") as dst:
                shutil.copyfileobj(src, dst, 1024**2)
            inspect(root / name)
    return expected


def api(rid, file=None):
    if file is None:
        request = Request(f"https://api.github.com/repos/{REPO}/releases/{rid}")
    else:
        path = f"https://uploads.github.com/repos/{REPO}/releases/{rid}/assets?name={file.name}"
        kind = {".zip": "application/zip", ".gz": "application/gzip"}.get(
            file.suffix, "text/plain"
        )
        request = Request(
            path,
            method="POST",
            headers={"Content-Type": kind},
        )
    request.add_unredirected_header("Authorization", "Bearer " + os.environ["GH_TOKEN"])
    if file is None:
        with urlopen(request, timeout=30) as response:
            return json.load(response)
    with file.open("rb") as data:
        request.data = data
        request.add_header("Content-Length", str(file.stat().st_size))
        with urlopen(request, timeout=300) as response:
            return json.load(response)


def stage(root):
    if not __debug__:
        raise RuntimeError("Verification requires assertions")
    rid = int(os.environ["RELEASE_ID"])
    inputs = json.loads(os.environ.pop("BANKML_STANDALONE_INPUTS"))
    assert rid == inputs["id"] and set(inputs["files"]) == set(TARGETS)
    release = api(rid)
    assert release["draft"] and not release["prerelease"]
    assert release["target_commitish"] == inputs["commit"]
    tag = release["tag_name"]
    assert re.fullmatch(r"v\d+\.\d+\.\d+", tag) and tag == inputs["tag"]
    version = tag[1:]
    wheels = {
        f"bank_model-{version}-py3-none-manylinux_2_17_{a}.manylinux2014_{a}.whl"
        for a in ("aarch64", "x86_64")
    }
    existing = {f["name"]: f for f in release["assets"]}
    assert len(existing) == len(release["assets"]) and wheels <= set(existing)
    with ThreadPoolExecutor(max_workers=3) as pool:
        parts = [
            pool.submit(download, root, version, key, d)
            for key, d in inputs["files"].items()
        ]
        packages = set.union(*(p.result() for p in parts))
    assert len(packages) == 6
    expected = {name: digest(root / name) for name in packages}
    for name in wheels:
        expected[name] = existing[name]["digest"]
        assert expected[name] == inputs["wheels"][name]
    checks = root / "SHA256SUMS"
    checks.write_text("".join(f"{expected[n][7:]}  {n}\n" for n in sorted(expected)))
    expected[checks.name] = digest(checks)
    assert set(existing) <= set(expected)
    for name, old in existing.items():
        assert old["state"] == "uploaded" and old["digest"] == expected[name]
    assert api(rid)["draft"]
    for name in sorted(packages) + [checks.name]:
        if name in existing:
            continue
        uploaded = api(rid, root / name)
        assert uploaded["state"] == "uploaded" and uploaded["digest"] == expected[name]
        print("Verified upload", name, uploaded["digest"])
    done = api(rid)
    assert done["draft"] and len(done["assets"]) == len(expected)
    assert {a["name"]: a["digest"] for a in done["assets"]} == expected
    print("Verified all eight packages in the release draft")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        stage(Path(directory))
