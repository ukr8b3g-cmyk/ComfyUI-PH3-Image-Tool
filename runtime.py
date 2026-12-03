"""Lazy ComfyUI environment access, kept out of pure modules/tests."""
from functools import lru_cache
from pathlib import Path
from .storage import Store
from .cutout_model import MODELS as CUTOUT_MODELS

TOOL_VERSION = "0.9.4"

@lru_cache(maxsize=1)
def get_store():
    import folder_paths
    return Store(Path(folder_paths.get_user_directory()) / "default" / "ph3_image_tool")


def model_catalog():
    import folder_paths
    import nodes
    from comfy.samplers import KSampler
    from .generation import CORE_NODES, NATIVE_NODES
    from .processing import onnx_available
    result = {}
    for category in ("diffusion_models", "text_encoders", "vae", "loras"):
        try:
            result[category] = folder_paths.get_filename_list(category)
        except KeyError:
            result[category] = []
    result["samplers"] = list(KSampler.SAMPLERS)
    result["schedulers"] = list(KSampler.SCHEDULERS)
    result["missing_nodes"] = [name for name in CORE_NODES if name not in nodes.NODE_CLASS_MAPPINGS]
    result["native_image_missing_nodes"] = [name for name in NATIVE_NODES if name not in nodes.NODE_CLASS_MAPPINGS]
    result["enhancer_available"] = "TextGenerateV2" in nodes.NODE_CLASS_MAPPINGS
    result["native_enhancer_available"] = result["enhancer_available"] and "JsonExtractString" in nodes.NODE_CLASS_MAPPINGS
    cutout_dir = Path(folder_paths.models_dir) / "rembg"
    isnet_name = CUTOUT_MODELS["isnet"].filename
    result["cutout"] = {"onnx_available": onnx_available(), "model_available": (cutout_dir / isnet_name).is_file(),
                         "inspyrenet_available": (cutout_dir / CUTOUT_MODELS["inspyrenet"].filename).is_file(),
                         "model": isnet_name, "network_downloads": False, "download_on_confirmation": True,
                         "runtime_setup_on_confirmation": True}
    result["storage"] = str(get_store().root)
    return result
