"""Exercise the public wheel in an otherwise empty Jupyter kernel."""

import os
import sys
import tempfile
from pathlib import Path

from jupyter_client.manager import start_new_kernel

CELL = """
import sys
import os
import tempfile
import importlib.util
from pathlib import Path
import time
deps = ("numpy", "pandas", "scipy", "lightgbm", "pyarrow", "ipywidgets")
preexisting = [name for name in deps if importlib.util.find_spec(name)]
assert not preexisting, preexisting
events = []
denied = []
def audit(event, args):
    if event in ("subprocess.Popen", "os.exec", "os.system", "os.spawn", "os.posix_spawn", "os.fork", "socket.connect"):
        events.append(event)
        raise RuntimeError(event)
    if RESTRICT:
        if event == "open" and args[2] & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
            targets = args[:1]
        elif event in ("os.rename", "os.link", "os.symlink"):
            targets = args[:2]
        elif event in ("os.remove", "os.rmdir", "os.mkdir", "os.chdir"):
            targets = args[:1]
        else:
            return
        for target in targets:
            if isinstance(target, int):
                continue
            path = Path(os.fsdecode(target)).resolve()
            if event == "os.mkdir" and path == DEFAULT_CACHE and not denied:
                denied.append(path)
                raise PermissionError("Jupyter denies the default cache")
            if path != ROOT and ROOT not in path.parents:
                events.append((event, str(target)))
                raise PermissionError(events[-1])
ORIGINAL = Path.cwd()
DEFAULT_CACHE = Path(os.environ["BANKML_CACHE_DIR"]).resolve()
ROOT = ORIGINAL / "simulation/workspace/allowed" if RESTRICT else ORIGINAL
if RESTRICT:
    # Catch even lazy standard-library codec caches during the first wheel read.
    sys.dont_write_bytecode = False
if hasattr(sys, "addaudithook"):
    sys.addaudithook(audit)
elif RESTRICT:
    DEFAULT_CACHE.write_text("blocked")
    denied.append(DEFAULT_CACHE)
sys.path.insert(0, WHEEL)
import bankml
assert bankml.__version__ == VERSION and {"ui", "dt_ui"}.issubset(dir(bankml))
assert "bankml.license" not in sys.modules
if RESTRICT:
    bankml._locations.bank_folder = ROOT.name
    bankml._locations.bank_parent = ROOT.parent
    panel = bankml.ui()
    assert denied == [DEFAULT_CACHE]
    assert panel.work_dir == ROOT and Path.cwd() == ORIGINAL
    assert Path(tempfile.gettempdir()) == ROOT / ".bankml-cache"
    assert Path(sys.pycache_prefix) == ROOT / ".bankml-cache"
    assert ROOT / ".bankml-cache" in bankml.runtime_path.parents
    assert (ROOT / ".bankml-license/machine").read_text() == bankml.license_status().machine
else:
    assert not bankml.license_status().active
    panel = bankml.ui()
assert not bankml.license_status().active
display(panel)
assert panel.children[-1] is panel.locked and "Bank Model" in panel.header.value
alt = bankml.dt_ui()
assert alt.children[-1] is alt.locked and "Datatist Model" in alt.header.value
display(alt)
for view in (panel, alt):
    for item in (view.header, view.status_text, view.machine_text, view.token, view.feedback):
        assert item.style._model_name == "DescriptionStyleModel"
panel.license_btn.click()
assert panel.children[-1] is panel.activation
panel.token.value = "A"*128
panel.activate_btn.click()
assert "签名无效" in panel.feedback.value
for fn in ("train","import_data","evaluate","check","resources","load","inspect_data"):
    try:
        getattr(bankml,fn)(*{"evaluate":([],[]),"check":(),"resources":()}.get(fn,("x",)))
    except bankml.LicenseError:
        pass
    else:
        raise AssertionError(fn)
assert not events, events
assert "bankml.notebook" not in sys.modules
assert bankml.runtime_mode == "embedded"
print("Locked UI, API and encrypted business modules verified.")
"""


def verify(wheel, version, restricted):
    seen = False
    with tempfile.TemporaryDirectory() as folder:
        if restricted:
            (Path(folder) / "simulation/workspace").mkdir(parents=True)
        env = {
            **os.environ,
            "BANKML_LICENSE_DIR": str(Path(folder) / "license"),
            "BANKML_CACHE_DIR": str(Path(folder) / "cache"),
        }
        kernel, client = start_new_kernel(cwd=folder, startup_timeout=90, env=env)
        try:
            setup = f"WHEEL = {str(wheel.resolve(strict=True))!r}\nVERSION = {version!r}\n"
            setup += f"RESTRICT = {restricted!r}\n"
            request = client.execute(setup + CELL, store_history=False)
            while True:
                msg = client.get_iopub_msg(timeout=120)
                if msg["parent_header"].get("msg_id") != request:
                    continue
                data = msg["content"]
                if msg["msg_type"] == "display_data":
                    seen |= "application/vnd.jupyter.widget-view+json" in data["data"]
                if msg["msg_type"] == "error":
                    raise AssertionError("\n".join(data["traceback"]))
                if msg["msg_type"] == "status" and data["execution_state"] == "idle":
                    break
        finally:
            client.stop_channels()
            kernel.shutdown_kernel(now=True)
    if not seen:
        raise AssertionError("Missing Jupyter widget output")
    print("Jupyter import, embedded dependencies, offline execution and license checks passed.")


if __name__ == "__main__":
    for restricted in (False, True):
        verify(Path(sys.argv[1]), sys.argv[2], restricted)
