"""Exercise the public wheel in an otherwise empty Jupyter kernel."""

import os
import sys
import tempfile
from pathlib import Path

from jupyter_client.manager import start_new_kernel

CELL = """
import sys
import importlib.util
from pathlib import Path

dependencies = ["numpy", "pandas", "scipy", "lightgbm", "pyarrow", "ipywidgets"]
assert not any(importlib.util.find_spec(name) for name in dependencies)
events = []
def audit(event, args):
    if event in {"subprocess.Popen", "os.exec", "os.system", "os.spawn", "os.posix_spawn", "os.fork", "socket.connect"}:
        events.append(event)
        raise AssertionError(event)
sys.addaudithook(audit)
sys.path.insert(0, WHEEL)
import bankml
assert bankml.__version__ == VERSION
assert not bankml.license_status().active
assert len(bankml.license_status().machine) == 8
app = bankml.ui()
display(app)
assert app.children[-1] is app.locked
app.license_btn.click()
app.token.value = "A" * 128
app.activate_btn.click()
assert not bankml.license_status().active
assert "签名无效" in app.feedback.value
for action in (lambda: bankml.check(), lambda: bankml.train("test")):
    try:
        action()
    except bankml.LicenseError:
        pass
    else:
        raise AssertionError("License check failed")
for name in dependencies:
    module = __import__(name)
    assert Path(module.__file__).is_relative_to(bankml.runtime_path)
assert not events, events
"""


def verify(wheel, version):
    seen = False
    with tempfile.TemporaryDirectory() as folder:
        env = {
            **os.environ,
            "BANKML_LICENSE_DIR": str(Path(folder) / "license"),
            "BANKML_CACHE_DIR": str(Path(folder) / "cache"),
        }
        kernel, client = start_new_kernel(cwd=folder, startup_timeout=90, env=env)
        try:
            setup = f"WHEEL = {str(wheel.resolve(strict=True))!r}\nVERSION = {version!r}\n"
            request = client.execute(setup + CELL)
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
    verify(Path(sys.argv[1]), sys.argv[2])
