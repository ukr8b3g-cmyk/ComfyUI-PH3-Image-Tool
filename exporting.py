"""Explicit, reproducible image encoding using ComfyUI's existing Pillow.
Exports use the same encoder for the preview, folder output and browser download.
"""
from __future__ import annotations
import io
import re
import os
from pathlib import Path
from .output_locations import resolve
from .output_saving import options as output_options
from PIL import Image, ImageColor, features
from .schema import ToolError, number, dimensions


def encode_image(image, options=None):
    options = options or {}
    if not isinstance(options, dict):
        raise ToolError("INVALID_EXPORT", "Export settings must be an object")
    kind = options.get("format", "png")
    if kind not in {"png", "webp", "jpeg"}:
        raise ToolError("INVALID_FORMAT", "Choose PNG, WebP or JPEG")
    dimensions(*image.size)
    quality = number(options.get("quality", 92), 1, 100, "quality", True)
    compression = number(options.get("png_compression", 6), 0, 9, "PNG compression", True)
    lossless = options.get("webp_lossless", False)
    preserve = options.get("preserve_alpha", True)
    if not isinstance(lossless, bool) or not isinstance(preserve, bool):
        raise ToolError("INVALID_EXPORT", "Alpha and lossless settings must be boolean")
    matte = options.get("matte", "#ffffff")
    if not isinstance(matte, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", matte):
        raise ToolError("INVALID_COLOR", "Export matte must be a six-digit color")
    rgba = image.convert("RGBA")
    if kind == "jpeg" or not preserve:
        bg = Image.new("RGBA", rgba.size, ImageColor.getrgb(matte)+(255,))
        bg.alpha_composite(rgba)
        rgba = bg.convert("RGB")
    out = io.BytesIO()
    if kind == "png":
        rgba.save(out, format="PNG", compress_level=compression)
    elif kind == "webp":
        if not features.check("webp"):
            raise ToolError("WEBP_UNAVAILABLE", "This Pillow build does not support WebP", 409)
        rgba.save(out, format="WEBP", quality=quality, lossless=lossless, method=4, exact=True)
    else:
        rgba.save(out, format="JPEG", quality=quality, subsampling=0, optimize=True)
    return out.getvalue(), "image/"+kind

def save_export(store, request):
    config = output_options({"output_location": request.get("location", ""),
                             "save_image_directory": request.get("directory", "")})
    root = resolve(store, config.get("location", ""))
    directory = (root / config["directory"]).resolve()
    if not directory.is_relative_to(root):
        raise ToolError("INVALID_OUTPUT", "Choose a subfolder within the output folder")
    if os.name == "nt" and any(part.endswith((" ", ".")) or Path(part).is_reserved()
                               for part in config["directory"].split("/") if part):
        raise ToolError("INVALID_OUTPUT", "Invalid Windows subfolder name")
    title = request.get("title", "image")
    if not isinstance(title, str):
        raise ToolError("INVALID_EXPORT", "Invalid image title")
    stem = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", title)[:100].strip().rstrip(". ") or "image"
    if Path(stem).is_reserved():
        stem = "_" + stem
    raw, mime = encode_image(store.image(request["asset"]), request)
    suffix = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}[mime]
    try:
        directory.mkdir(parents=True, exist_ok=True)
        for counter in range(10000):
            path = directory / (stem + (f"_{counter}" if counter else "") + suffix)
            try:
                stream = path.open("xb")
            except FileExistsError:
                continue
            try:
                with stream:
                    stream.write(raw)
            except OSError:
                path.unlink(missing_ok=True)
                raise
            return {"path": str(path)}
    except OSError as exc:
        raise ToolError("EXPORT_WRITE_FAILED", f"Could not write to {directory}: {exc.strerror}") from exc
    raise ToolError("OUTPUT_FULL", "Could not allocate an output filename")
