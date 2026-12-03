"""Optional CPU runtime for PH3 cutouts, installed only after explicit confirmation."""
import importlib
import importlib.util
import logging
import os
import shutil
import subprocess
import sys
import threading

from .schema import ToolError

_setup_lock = threading.Lock()


def onnx_available():
    try:
        from onnxruntime import InferenceSession, get_available_providers
        return callable(InferenceSession) and "CPUExecutionProvider" in get_available_providers()
    except (ImportError, OSError, RuntimeError, ValueError):
        return False


def setup(confirmed):
    if confirmed is not True:
        raise ToolError("CONSENT_REQUIRED", "Confirm ONNX Runtime setup first.", 403)
    with _setup_lock:
        if onnx_available():
            return {"onnx_available": True}
        if importlib.util.find_spec("onnxruntime") is not None:
            raise ToolError("ONNX_IMPORT_FAILED", "The installed ONNX Runtime cannot load its CPU provider. Check the ComfyUI Python environment.", 409)
        if importlib.util.find_spec("pip") is not None:
            command = [sys.executable, "-m", "pip", "install", "--only-binary=:all:", "onnxruntime"]
        elif uv := shutil.which("uv"):
            command = [uv, "pip", "install", "--python", sys.executable, "--only-binary", ":all:", "onnxruntime"]
        else:
            raise ToolError("INSTALLER_MISSING", "ONNX Runtime setup requires pip in ComfyUI's Python or uv on PATH.", 409)
        try:
            result = subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                                    env={**os.environ, "PIP_NO_INPUT":"1", "PIP_DISABLE_PIP_VERSION_CHECK":"1"},
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as exc:
            raise ToolError("ONNX_SETUP_FAILED", f"Could not start the ONNX Runtime installer: {exc}", 500) from exc
        if result.returncode:
            logging.getLogger(__name__).error("ONNX Runtime setup failed:\n%s", result.stdout)
            raise ToolError("ONNX_SETUP_FAILED", "ONNX Runtime installation failed. Check the ComfyUI console and retry.", 500)
        importlib.invalidate_caches()
        if not onnx_available():
            raise ToolError("ONNX_IMPORT_FAILED", "ONNX Runtime was installed but its CPU provider could not load. Restart ComfyUI and check the environment.", 409)
        return {"onnx_available": True}
