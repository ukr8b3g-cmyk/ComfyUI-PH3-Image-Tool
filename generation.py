"""Build standard ComfyUI API graphs. No model loading or nested execution here."""
from __future__ import annotations
import math
import secrets
import numpy as np
from PIL import Image
from .schema import ToolError, SIGMAS, MAX_SIDE, number, dimensions, extra_loras
from .selection_blend import feather_selection
from .manga_presets import PRESETS as MANGA_PRESETS
from . import lettering
from .manga import MANGA_PROMPT, options as manga_options, store_finish, available as manga_available

CORE_NODES = ("UNETLoader", "CLIPLoader", "VAELoader", "LoraLoaderModelOnly",
              "MiniMaxH3SigmaShift", "PH3ImageConditioning", "ManualSigmas",
              "BasicGuider", "RandomNoise", "KSamplerSelect", "SamplerCustomAdvanced", "VAEDecode")
MODEL_FIELDS = {"unet_name": "diffusion_models", "clip_name": "text_encoders", "vae_name": "vae", "lora_name": "loras"}
NATIVE_IMAGE = "minimax_h3_image"
NATIVE_REFERENCE_MAX_PIXELS = 8_500_000
NATIVE_SAMPLING_DEFAULTS = {"sampler_name": "euler", "scheduler": "simple", "steps": 6, "cfg": 1.0, "denoise": 1.0}
NATIVE_NODES = ("UNETLoader", "CLIPLoader", "VAELoader", "MiniMaxH3ImageConditioning",
                "ConditioningZeroOut", "KSampler", "VAEDecode")
OUTPAINT_MASK_NODES = ("ImageScale", "VAEEncode", "ImageToMask", "SetLatentNoiseMask")
ENHANCER_NODES = ("CLIPLoader", "TextGenerateV2", "PH3ImageToolTextResult", "PH3ImageToolAsset")
NATIVE_ENHANCER_SYSTEM = (
    'Return one valid JSON object in the format {"expanded_caption":"Image prompt here"}. '
    "Use double quotes for the key and value, and escape embedded double quotes. "
    "Describe the finished image in English with detail proportionate to the request. "
    "Do not turn the user's instructions into visible lettering. If exact lettering is requested, "
    "quote it in its original language, preserving spelling, spacing, punctuation, line breaks and "
    "the requested placement and writing direction. Use only supplied references, numbered in input "
    "order, and borrow only the features assigned to each reference."
)
NATIVE_ENHANCER_TASKS = {
    "new": (
        "Start with the intended image and its composition, including relevant positions and counts. "
        "Then describe the subjects, their actions and the visible style. If lettering is not requested, "
        "describe an image without lettering."
    ),
    "full": (
        "Identify relevant content in <Picture 1>, the source image, and the roles of any additional "
        "references. Describe the finished image, separating the requested changes from the features "
        "that stay. Preserve unrelated details and existing lettering unless the request changes them."
    ),
    "selection": (
        "Use <Picture 1> as the source crop with surrounding context. The selection outline is not shown. "
        "Locate the requested target by visible features or positions within the crop. Describe the "
        "finished local edit and the adjustments needed to fit it into its surroundings. Preserve "
        "unrelated details, including any lettering the request leaves unchanged. Refer to the existing "
        "background as unchanged, including its color and tone, unless the requested edit changes it."
    ),
}


def check_native_reference(size, source, index=None):
    short_edge = min(size)
    # MiniMaxH3ImageConditioning uses a 1024 short edge for vision and
    # clamps the VAE short edge to 1024–2048. The VAE size bounds both paths.
    scale = min(max(short_edge, 1024), 2048) / short_edge
    w, h = (max(32, round(side * scale / 32) * 32) for side in size)
    if max(w, h) <= MAX_SIDE and w * h <= NATIVE_REFERENCE_MAX_PIXELS:
        return
    label = {"selection": "Selection crop", "canvas": "Source image",
             "additional": f"Reference image {index}", "lettering": "Lettering reference"}[source]
    hint = ("Widen the selection or increase Context padding in Settings." if source == "selection"
            else "Use an image with a less extreme aspect ratio.")
    raise ToolError(
        "NATIVE_REFERENCE_TOO_LARGE",
        f"{label} would resize to {w} × {h} px in MiniMax-H3-Image. "
        f"The reference limit is {MAX_SIDE} px on the long side and {NATIVE_REFERENCE_MAX_PIXELS / 1_000_000:g} MP. {hint}",
        details={"source": source, "index": index, "width": w, "height": h,
                 "max_side": MAX_SIDE, "max_pixels": NATIVE_REFERENCE_MAX_PIXELS},
    )


def fit_generation(width, height, megapixels=1.0, *, upscale=False):
    number(megapixels, 0.25, 8.5, "max_megapixels")
    scale = math.sqrt(megapixels * 1_000_000 / (width * height))
    scale = min(scale, MAX_SIDE / max(width, height) if upscale else 1.0)
    # Both axes use the native 32-pixel grid. The full crop is mapped back, never center-cropped.
    w = max(32, int(width * scale / 32) * 32)
    h = max(32, int(height * scale / 32) * 32)
    while w * h > megapixels * 1_000_000 and max(w, h) > 32:
        if w >= h:
            w -= 32
        else:
            h -= 32
    dimensions(w, h)
    return w, h


def checked_sigmas(value):
    try:
        values = [float(part.strip()) for part in str(value).split(",")]
    except ValueError as exc:
        raise ToolError("INVALID_SIGMAS", "Sigma schedule must be comma-separated numbers") from exc
    if not 3 <= len(values) <= 65 or values[0] != 1 or values[-1] != 0:
        raise ToolError("INVALID_SIGMAS", "Use 3–65 sigmas starting at 1 and ending at 0")
    if any(not math.isfinite(x) or x < 0 or x > 1 for x in values) or any(a <= b for a, b in zip(values, values[1:])):
        raise ToolError("INVALID_SIGMAS", "Sigmas must be finite and strictly decreasing")
    return ", ".join(str(x) for x in values)


def model_config(settings, available):
    native = settings.get("model_engine") == NATIVE_IMAGE
    config = {"model_engine": NATIVE_IMAGE} if native else {}
    for key, category in MODEL_FIELDS.items():
        if native and key == "lora_name":
            continue
        field = f"h3_image_{key}" if native else key
        value = settings.get(field, "")
        if value not in available.get(category, []):
            raise ToolError("MISSING_MODEL", f"Select an installed {field}; no model was downloaded or substituted")
        config[key] = value
    raw_seed = str(settings.get("seed", "42"))
    if not raw_seed.isdecimal() or int(raw_seed) > 2**53 - 1:
        raise ToolError("INVALID_SEED", "Seed must be 0–9007199254740991 (exact browser integer range)")
    config["seed"] = int(raw_seed)
    if native:
        config["sampling"] = {
            key: settings.get(f"h3_image_{key}", default) for key, default in NATIVE_SAMPLING_DEFAULTS.items()
        }
        sampling = config["sampling"]
        if sampling["sampler_name"] not in available.get("samplers", ["euler"]):
            raise ToolError("MISSING_SAMPLER", "Selected sampler is unavailable")
        if sampling["scheduler"] not in available.get("schedulers", ["simple"]):
            raise ToolError("MISSING_SCHEDULER", "Selected scheduler is unavailable")
        sampling["steps"] = number(sampling["steps"], 1, 10000, "Steps", integer=True)
        sampling["cfg"] = number(sampling["cfg"], 0, 100, "CFG")
        sampling["denoise"] = number(sampling["denoise"], 0, 1, "Denoise")
        return config

    config["ph3_lora_strength"] = number(settings.get("ph3_lora_strength", 1.0), -10, 10, "P-H3 LoRA strength")
    config["extra_loras"] = []
    for slot in extra_loras(settings):
        if not slot.get("enabled") or not slot.get("name") or slot.get("strength", 1.0) == 0:
            continue
        if slot["name"] not in available.get("loras", []):
            raise ToolError("MISSING_MODEL", "Selected additional LoRA is not installed: " + slot["name"])
        config["extra_loras"].append({"name": slot["name"], "strength": slot.get("strength", 1.0)})
    config["enhancer_name"] = settings.get("enhancer_name", "")
    config["sampler"] = settings.get("sampler", "er_sde")
    if config["sampler"] not in available.get("samplers", ["er_sde", "euler"]):
        raise ToolError("MISSING_SAMPLER", "Selected sampler is unavailable")
    config["sigmas"] = checked_sigmas(settings.get("sigmas", SIGMAS))
    return config


def check_nodes(required, node_names):
    missing = [name for name in required if name not in node_names]
    if missing:
        raise ToolError("MISSING_NODES", "Update ComfyUI; missing nodes: " + ", ".join(missing))


def create_generation_job(store, record, request):
    request['unload_after_generation'] = record['document']['settings'].get('unload_after_generation') is True
    if request['unload_after_generation']:
        from .model_memory import supported
        if not supported():
            raise ToolError('OFFLOAD_UNAVAILABLE', 'Model offload needs a newer ComfyUI. Disable it in Settings or update ComfyUI.')
    job = store.create_job(record['id'], request)
    return job, build_graph(job)


def prepare_variant(store, record, job_id, available, node_names):
    previous = store.job(job_id)
    request = previous["request"]
    if (previous["project_id"] != record["id"] or previous["status"] != "succeeded"
            or not previous["results"] or request["mode"] not in {"new", "full", "selection", "outpaint"}):
        raise ToolError("INVALID_VARIANT", "Choose a completed image candidate from this project")
    config = request["config"]
    native = config.get("model_engine") == NATIVE_IMAGE
    model_nodes = NATIVE_NODES if native else CORE_NODES
    check_nodes((*model_nodes, "PH3ImageToolResult", "PH3ImageToolAsset"), node_names)
    if request["mode"] == "outpaint":
        if native and not request.get("use_outpaint_conditioning_latent"):
            check_nodes(OUTPAINT_MASK_NODES, node_names)
        slot = config.get("outpaint_lora")
        if slot:
            check_nodes(("LoraLoaderModelOnly",), node_names)
            if slot["name"] not in available.get("loras", []):
                raise ToolError("MISSING_MODEL", "Candidate LoRA is no longer installed: " + slot["name"])
    if native and request.get("crop_asset"):
        check_native_reference(store.image_size(request["crop_asset"]),
                               "selection" if request["mode"] == "selection" else "canvas")
    if native:
        for index, ref in enumerate(request.get("references", []), 1):
            check_native_reference(store.image_size(ref["asset"]), "additional", index)
    # Use the saved graph inputs, including models and references, even if the editor has moved on.
    for field, category in MODEL_FIELDS.items():
        if field in config and config[field] not in available.get(category, []):
            raise ToolError("MISSING_MODEL", "Candidate model is no longer installed: " + config[field])
    for slot in config.get("extra_loras", []):
        if slot["name"] not in available.get("loras", []):
            raise ToolError("MISSING_MODEL", "Candidate LoRA is no longer installed: " + slot["name"])
    sampling = config.get("sampling", {})
    sampler = sampling.get("sampler_name", "euler") if native else config["sampler"]
    if sampler not in available.get("samplers", ["er_sde", "euler"]):
        raise ToolError("MISSING_SAMPLER", "Candidate sampler is no longer available: " + sampler)
    if native and sampling.get("scheduler", "simple") not in available.get("schedulers", ["simple"]):
        raise ToolError("MISSING_SCHEDULER", "Candidate scheduler is no longer available")
    from .output_saving import options as output_options
    seed = secrets.randbelow(2**53)
    request = {**request, "variant_of": job_id, "document_revision": record["revision"],
               "config": {**config, "seed": seed if seed != config["seed"] else seed ^ 1},
               "output_save": output_options(record["document"]["settings"])}
    request.pop("preview_only", None)
    # Keep the original canvas_revision so edits made since the source snapshot remain protected.
    return create_generation_job(store, record, request)


def prepare_job(store, project_id, payload, available, node_names):
    record = store.read(project_id)
    if payload.get("revision") != record["revision"]:
        raise ToolError("SAVE_CONFLICT", "Save/reload the current project before generating", 409)
    doc = record["document"]
    mode = payload.get("mode", "selection")
    if mode == "variant":
        return prepare_variant(store, record, payload.get("variant_of"), available, node_names)
    if mode not in {"new", "full", "selection", "outpaint", "enhance", "manga", "lettering"}:
        raise ToolError("INVALID_MODE", "Unknown generation mode")
    enhance = mode == "enhance"
    settings = doc["settings"]
    native = settings.get("model_engine") == NATIVE_IMAGE
    native_enhance = enhance and native
    model_nodes = NATIVE_NODES if native else CORE_NODES
    required = ENHANCER_NODES if enhance else (*model_nodes, "PH3ImageToolResult", "PH3ImageToolAsset")
    if native_enhance:
        required = (*required, "JsonExtractString")
    check_nodes(required, node_names)
    if enhance:
        field = "h3_image_enhancer_name" if native_enhance else "enhancer_name"
        name = settings.get(field)
        if name not in available.get("text_encoders", []):
            raise ToolError("MISSING_ENHANCER", "Select an installed prompt enhancer")
        config = {"enhancer_name": name}
        if native_enhance:
            config["model_engine"] = NATIVE_IMAGE
    else:
        config = model_config(settings, available)
    if mode == "lettering":
        opts = lettering.options(payload.get('lettering', {}))
        size = fit_generation(*lettering.material_size(opts), settings.get('max_megapixels', 1.0))
        request = lettering.request(store, record, payload, config, size)
        if native and request["crop_asset"]:
            check_native_reference(store.image_size(request["crop_asset"]), "lettering")
        from .output_saving import options as output_options
        request['output_save']=output_options(doc['settings'])
        return create_generation_job(store, record, request)
    prompt = doc["prompt"].get("original" if enhance else doc["prompt"]["source"], "").strip()
    if mode == "manga":
        if not manga_available():
            raise ToolError("MANGA_UNAVAILABLE", "Manga finishing needs an existing OpenCV installation", 409)
        preset = payload.get('manga_preset')
        if preset is not None and (not isinstance(preset, str) or preset not in MANGA_PRESETS):
            raise ToolError('INVALID_MANGA', 'Unknown manga preset')
        prompt = MANGA_PRESETS[preset] if preset else MANGA_PROMPT
    if mode == "outpaint":
        prefix = "h3_image_" if native else ""
        name = payload.get("outpaint_lora", settings.get(prefix + "outpaint_lora", ""))
        if not isinstance(name, str):
            raise ToolError("INVALID_LORA", "Choose an installed outpaint LoRA")
        if name:
            strength = number(payload.get("outpaint_lora_strength", settings.get(prefix + "outpaint_lora_strength", 1.0)), -10, 10, "Outpaint LoRA strength")
            if strength:
                if name not in available.get("loras", []):
                    raise ToolError("MISSING_MODEL", "Select an installed outpaint LoRA")
                check_nodes(("LoraLoaderModelOnly",), node_names)
                config["outpaint_lora"] = {"name": name, "strength": strength}
        if native:
            check_nodes(OUTPAINT_MASK_NODES, node_names)
        description = payload.get("outpaint_prompt", "")
        if not isinstance(description, str) or len(description) > 16000:
            raise ToolError("INVALID_PROMPT", "Outpaint description must be text of at most 16000 characters")
        prompt = description.strip() or "Continue the existing scene."
    if not prompt:
        raise ToolError("EMPTY_PROMPT", "Enter an instruction before generating")
    width, height = doc["width"], doc["height"]
    source_asset = payload.get("source_asset")
    scope = mode
    if enhance:
        scope = payload.get("enhance_scope", "full" if source_asset else "new")
        if scope not in ("new", "full", "selection"):
            raise ToolError("INVALID_MODE", "Unknown prompt enhancement scope")
        if scope == "new":
            source_asset = None
    crop_asset = None
    line_guide = None
    selected_mask = None
    latent_source_asset = None
    region = [0, 0, width, height]
    if scope in {"full", "selection", "manga", "outpaint"}:
        source = store.image(source_asset)
        if source.size != (width, height):
            raise ToolError("SOURCE_SIZE", "Source snapshot must match the document canvas")
        if scope == "selection":
            mask = store.image(doc.get("selection_asset")).getchannel("R")
            if mask.size != source.size:
                raise ToolError("MASK_SIZE", "Selection mask must match the document canvas")
            bounds = mask.getbbox()
            if not bounds:
                raise ToolError("EMPTY_SELECTION", "Draw a selection first")
            context = number(settings.get("context", .25), 0, 1, "context")
            feather = number(settings.get("feather", 4), 0, 64, "feather")
            left, top, right, bottom = bounds
            pad = math.ceil(max(right - left, bottom - top) * context + feather * 2)
            left, top = max(0, left - pad), max(0, top - pad)
            right, bottom = min(width, right + pad), min(height, bottom + pad)
            region = [left, top, right - left, bottom - top]
        if mode == "outpaint":
            padding = payload.get("padding")
            sides = ("left", "top", "right", "bottom")
            if not isinstance(padding, dict) or set(padding) != set(sides):
                raise ToolError("INVALID_PADDING", "Enter padding for each of the four edges")
            left, top, right, bottom = [number(padding[k], 0, MAX_SIDE, k, integer=True) for k in sides]
            if not any((left, top, right, bottom)):
                raise ToolError("INVALID_PADDING", "Extend at least one edge")
            size = dimensions(width + left + right, height + top + bottom)
            region = [0, 0, *size]
        if native and not enhance:
            check_native_reference(region[2:], "selection" if scope == "selection" else "canvas")
        if scope == "selection":
            if not enhance:
                softened = feather_selection(mask, feather, (left, top, right, bottom))
                selected_mask = store.put_image(softened)["asset"]
            source = source.crop((left, top, right, bottom))
        if mode == "outpaint":
            guide = Image.new("RGBA", size, (128, 128, 128, 255))
            guide.alpha_composite(source, dest=(left, top))
            if not native and len(doc.get("references", [])) < 7:
                hint = outpaint_guide(source, guide, left, top)
                if hint is not None:
                    line_guide = store.put_image(hint)["asset"]
            if native and config.get("outpaint_lora"):
                # Keep the trained gray cue in Picture 1. Extend the source edge for
                # VAE encoding so partially masked latent cells do not retain gray.
                opaque_source = guide.crop((left, top, left + width, top + height))
                padded = np.pad(np.asarray(opaque_source), ((top, bottom), (left, right), (0, 0)), mode="edge")
                latent_source_asset = store.put_image(Image.fromarray(padded))["asset"]
            source = guide
            border = Image.new("L", size, 255)
            border.paste(0, (left, top, left + width, top + height))
            selected_mask = store.put_image(border)["asset"]
        crop_asset = store.put_image(source)["asset"]
    elif mode != "new" and not enhance:
        raise ToolError("MISSING_SOURCE", "An image source is required")
    # A tiny selection can produce too few image tokens for the native model.
    # Render the crop at the chosen generation budget and place it back at its original size.
    gen_width, gen_height = fit_generation(region[2], region[3], settings.get("max_megapixels", 1.0),
                                           upscale=mode == "outpaint" or (native and mode == "selection"))
    refs = [] if mode == "new" or (enhance and not crop_asset) else doc.get("references", [])
    if native and not enhance:
        for index, ref in enumerate(refs, 1):
            check_native_reference(store.image_size(ref["asset"]), "additional", index)
    instruction = prompt
    if mode == "outpaint":
        edges = ", ".join(k for k in sides if padding[k])
        instruction = (f"Edit <Picture 1>. Fill the gray padding on the {edges} with a seamless "
                       "continuation of the scene. Keep the original picture at its exact position "
                       "and scale. Continue lines, perspective, texture and lighting across its edges.\n" + prompt)
    if native and mode == "outpaint" and config.get("outpaint_lora"):
        instruction = ("Outpaint <Picture 1>: replace the solid gray areas with a seamless continuation "
                       "of the scene, keeping the existing picture unchanged.")
        if description.strip():
            instruction += " Scene: " + description.strip()
    if refs:
        role_text = " ".join(f"Use <Picture {i+2}> as a reference for {ref.get('role', 'appearance')}." for i, ref in enumerate(refs))
        instruction += "\n" + role_text
    if mode == "selection":
        if native:
            instruction += ("\nWithin this crop, make the requested change and the local adjustments "
                            "needed to fit it into the surroundings. Where the edit leaves the image "
                            "unchanged, match the original colors and tones in <Picture 1>, including "
                            "the existing background.")
        else:
            instruction += "\nKeep the original viewpoint, framing, lighting and unrelated details. Edit the requested subject within this crop."
    if line_guide:
        instruction += (f" Use <Picture {len(refs)+2}> as a guide to connect the lines at the edge. "
                        "Completely replace the gray area of <Picture 1> with finished detail in the style of the original image.")
        refs = [*refs, {"asset": line_guide, "role": "edge continuation guide"}]
    request = {"mode": mode, "canvas_revision": doc["canvas_revision"], "document_revision": record["revision"],
               "source_asset": source_asset if crop_asset else None, "crop_asset": crop_asset,
               "mask_asset": selected_mask, "region": region, "canvas": [width, height],
               "generation_size": [gen_width, gen_height], "prompt": prompt, "instruction": instruction,
               "prompt_source": "original" if enhance else doc["prompt"]["source"],
               "original_prompt": doc["prompt"]["original"], "references": refs, "config": config}
    if mode == "outpaint":
        if payload.get("preview_only") is True:
            request["preview_only"] = True
        if latent_source_asset:
            request["latent_source_asset"] = latent_source_asset
        request["original_prompt"] = description
        request["prompt_source"] = "original"
        request["padding"] = dict(zip(sides, (left, top, right, bottom)))
    if mode in {"new", "full", "selection", "outpaint"}:
        # The saved composite includes visible lettering and the canvas background, also for T2I.
        request["comparison_asset"] = doc.get("composite_asset") or request["source_asset"]
        plates = payload.get("comparison_plates")
        if plates is not None:
            if not isinstance(plates, dict) or set(plates) != {"base", "overlay"}:
                raise ToolError("INVALID_COMPARISON", "Expected a base image and an overlay")
            if any(store.image_size(asset) != (width, height) for asset in plates.values()):
                raise ToolError("SOURCE_SIZE", "Comparison images must match the canvas")
            request["comparison_plates"] = plates
    if mode == "selection":
        request.update(selection_asset=doc["selection_asset"], selection_feather=feather)
    if native_enhance or (enhance and "enhance_scope" in payload):
        request["enhance_scope"] = scope
    if mode == "manga":
        layer = next((l for l in doc['layers'] if l['id']==payload.get('source_layer_id') and l['type']=='image'), None)
        if layer is None or layer.get('locked'):
            raise ToolError('MISSING_SOURCE', 'Select an unlocked image layer for manga generation')
        request['source_layer'] = layer
        request['manga_preset'] = preset
        defaults = dict(screen_lines=250, black_point=.4 if preset=='bold' else .3) if preset else {}
        supplied = payload.get('manga_settings')
        if supplied is not None and not isinstance(supplied, dict):
            raise ToolError('INVALID_MANGA', 'Invalid manga settings')
        request['manga_settings'] = manga_options({**defaults, **(supplied or {})})
    from .output_saving import options as output_options
    request['output_save']=output_options(doc['settings'])
    return create_generation_job(store, record, request)


def build_graph(job):
    request, graph = job["request"], {}
    config = request["config"]
    def add(node_id, name, **inputs):
        graph[node_id] = {"class_type": name, "inputs": inputs}
        return [node_id, 0]
    images = []
    if request.get("crop_asset"):
        images.append(add("20", "PH3ImageToolAsset", asset_id=request["crop_asset"]))
    for index, ref in enumerate(request.get("references", [])):
        images.append(add(str(21 + index), "PH3ImageToolAsset", asset_id=ref["asset"]))
    if request["mode"] == "enhance":
        clip = add("1", "CLIPLoader", clip_name=config["enhancer_name"], type="minimax", device="default")
        inputs = {"clip": clip, "prompt": request["instruction"], "max_length": 1536,
                  "sampling_mode": "off", "thinking": True, "use_default_template": True, "mtp": "auto"}
        native = config.get("model_engine") == NATIVE_IMAGE
        if native:
            editing = bool(request.get("crop_asset"))
            scope = request.get("enhance_scope", "full" if editing else "new")
            task = NATIVE_ENHANCER_TASKS[scope]
            inputs.update({"system_prompt": NATIVE_ENHANCER_SYSTEM,
                           "prompt": task + "\n\nUser request:\n" + request["instruction"],
                           "max_length": 8196 if editing else 8192,
                           "sampling_mode": "on", "sampling_mode.temperature": 1.0, "sampling_mode.top_k": 20,
                           "sampling_mode.top_p": 0.95, "sampling_mode.min_p": 0.0,
                           "sampling_mode.repetition_penalty": 1.0, "sampling_mode.presence_penalty": 0.0,
                           "sampling_mode.seed": 0})
        for index, image in enumerate(images):
            inputs[f"images.image{index+1}"] = image
        text = add("2", "TextGenerateV2", **inputs)
        result_inputs = {"text": text, "job_id": job["id"], "clip": clip}
        if native:
            result_inputs["text"] = add("3", "JsonExtractString", json_string=text, key="expanded_caption")
            result_inputs["raw_text"] = text
        add("90", "PH3ImageToolTextResult", **result_inputs)
        return graph
    native = config.get("model_engine") == NATIVE_IMAGE
    model = add("1", "UNETLoader", unet_name=config["unet_name"], weight_dtype="default")
    if native and request["mode"] == "outpaint" and config.get("outpaint_lora"):
        slot = config["outpaint_lora"]
        model = add("2", "LoraLoaderModelOnly", model=model, lora_name=slot["name"], strength_model=slot["strength"])
    if not native:
        model = add("2", "LoraLoaderModelOnly", model=model, lora_name=config["lora_name"], strength_model=config.get("ph3_lora_strength", 1.0))
        for index, slot in enumerate(config.get("extra_loras", [])):
            if request["mode"] == "outpaint" and slot["name"] == config.get("outpaint_lora", {}).get("name"):
                continue
            model = add(str(30 + index), "LoraLoaderModelOnly", model=model,
                        lora_name=slot["name"], strength_model=slot["strength"])
        if request["mode"] == "outpaint" and config.get("outpaint_lora"):
            slot = config["outpaint_lora"]
            model = add("32", "LoraLoaderModelOnly", model=model, lora_name=slot["name"], strength_model=slot["strength"])
        model = add("3", "MiniMaxH3SigmaShift", model=model, shift_video=1.0, shift_audio=1.0)
    clip = add("4", "CLIPLoader", clip_name=config["clip_name"], type="minimax", device="default")
    vae = add("5", "VAELoader", vae_name=config["vae_name"])
    instruction = request["instruction"]
    if native and request.get("crop_asset") and request["mode"] != "outpaint" and not instruction.lstrip().lower().startswith("edit <picture 1>"):
        instruction = "Edit <Picture 1>. " + instruction
    width, height = request["generation_size"]
    cond_inputs = {"clip": clip, "vae": vae, "prompt": instruction, "width": width, "height": height}
    for index, image in enumerate(images):
        cond_inputs[f"images.image_{index+1}"] = image
    condition = add("6", "MiniMaxH3ImageConditioning" if native else "PH3ImageConditioning", **cond_inputs)
    if native:
        negative = add("7", "ConditioningZeroOut", conditioning=condition)
        sampling = {**NATIVE_SAMPLING_DEFAULTS, **config.get("sampling", {})}
        latent = ["6", 1]
        if request["mode"] == "outpaint" and not request.get("use_outpaint_conditioning_latent"):
            size = dict(width=width, height=height, crop="disabled")
            initial = images[0]
            if request.get("latent_source_asset"):
                initial = add("46", "PH3ImageToolAsset", asset_id=request["latent_source_asset"])
            source = add("40", "ImageScale", image=initial, upscale_method="lanczos", **size)
            encoded = add("41", "VAEEncode", pixels=source, vae=vae)
            matte = add("42", "PH3ImageToolAsset", asset_id=request["mask_asset"])
            matte = add("43", "ImageScale", image=matte, upscale_method="nearest-exact", **size)
            mask = add("44", "ImageToMask", image=matte, channel="red")
            latent = add("45", "SetLatentNoiseMask", samples=encoded, mask=mask)
        samples = add("11", "KSampler", model=model, seed=config["seed"], positive=condition,
                      negative=negative, latent_image=latent, **sampling)
    else:
        guider = add("7", "BasicGuider", model=model, conditioning=condition)
        noise = add("8", "RandomNoise", noise_seed=config["seed"])
        sampler = add("9", "KSamplerSelect", sampler_name=config["sampler"])
        sigmas = add("10", "ManualSigmas", sigmas=config["sigmas"])
        samples = add("11", "SamplerCustomAdvanced", noise=noise, guider=guider, sampler=sampler,
                      sigmas=sigmas, latent_image=["6", 1])
    decoded = add("12", "VAEDecode", samples=samples, vae=vae)
    add("90", "PH3ImageToolResult", images=decoded, job_id=job["id"], model=model, clip=clip, vae=vae)
    return graph


def restore_selection_colors(source, patch, mask):
    """Restore matching colors using evidence from the unselected part of the crop."""
    bounds = mask.getbbox()
    if source.size != patch.size or not bounds or mask.getextrema()[0] != 0:
        return patch

    original, generated, selection = np.asarray(source), np.asarray(patch), np.asarray(mask)
    # Sample the surrounding context to estimate small, consistent shifts per source color.
    stride = max(1, math.ceil(math.sqrt(selection.size / 65_536)))
    before, after = original[::stride, ::stride], generated[::stride, ::stride]
    sample_mask = selection[::stride, ::stride]
    opaque = (before[..., 3] == 255) & (after[..., 3] == 255)
    context = opaque & (sample_mask == 0)
    if np.count_nonzero(context) < 16:
        return patch
    # A small uniform change on its own may be the requested edit. Require evidence
    # of a distinct edit before treating similar colors elsewhere as drift.
    selected = opaque & (sample_mask >= 128)
    edits = after[selected, :3].astype(np.int16) - before[selected, :3]
    if np.count_nonzero(np.max(np.abs(edits), axis=1) >= 24) < 8:
        return patch

    base = before[context, :3].astype(np.int16)
    shift = after[context, :3].astype(np.int16) - base
    bins = (base // 32) @ np.array([64, 8, 1], dtype=np.int16)
    counts = np.bincount(bins, minlength=512)
    anchors = []
    for bucket in np.argsort(counts)[-8:]:
        if counts[bucket] < max(16, len(base) * .02):
            continue
        group = bins == bucket
        offset = np.median(shift[group], axis=0)
        spread = np.quantile(np.max(np.abs(shift[group] - offset), axis=1), .75)
        if 2 <= np.max(np.abs(offset)) <= 18 and spread <= 6:
            anchors.append((np.median(base[group], axis=0), offset, min(5, math.ceil(spread) + 1)))
    if not anchors:
        return patch

    # Preserve alpha and keep temporary arrays bounded for large selections.
    corrected = np.array(patch)
    left, top, right, bottom = bounds
    rows = max(1, 131_072 // (right - left))
    for y in range(top, bottom, rows):
        part = np.s_[y:min(y + rows, bottom), left:right]
        dst, src = corrected[part], original[part]
        valid = (selection[part] > 0) & (src[..., 3] == 255) & (dst[..., 3] == 255)
        base = src[valid, :3].astype(np.int16)
        actual = dst[valid, :3].astype(np.int16)
        shift = actual - base
        weight = np.zeros(len(base))
        for color, offset, inner in anchors:
            color_distance = np.max(np.abs(base - color), axis=1)
            error = np.max(np.abs(shift - offset), axis=1)
            # Fade at the limits so a color close to a background sample does not
            # cause a hard edge around the new subject.
            strength = np.clip((16 - color_distance) / 8, 0, 1)
            strength *= np.clip((2 * inner + 1 - error) / (inner + 1), 0, 1)
            np.maximum(weight, strength, out=weight)
        dst[valid, :3] = np.rint(actual - shift * weight[:, None]).astype(np.uint8)
    return Image.fromarray(corrected)


def guide_outpaint_edge(source, outside):
    """Continue a repeated edge pattern from an aligned strip inside the photograph.

    Row zero on each side faces the join. Only opaque, textured patches with a
    reliable interior match contribute. Feather overlapping patches and fade
    back to the neutral guide before the matched strip runs out.
    """
    h, w = source.shape[:2]
    reach = min(144, h // 4, w // 4)
    context = 32
    depth = min(reach, outside.shape[0])
    if depth < 8 or reach < 48:
        return False
    # Coarse matching keeps the search independent of the full canvas area.
    sample = source[:reach + context:4, ::4].astype(np.float32)
    gray = sample[..., :3] @ np.array([.299, .587, .114], dtype=np.float32)
    alpha = sample[..., 3]
    band = outside[:depth, :, :3]
    total = np.zeros(band.shape, np.float32)
    weights = np.zeros((depth, w), np.float32)
    confidence = np.zeros_like(weights)
    for start in sorted({*range(0, w - 63, 32), w - 64}):
        x = start // 4
        ref = gray[:8, x:x+16]
        contrast = ref.std()
        if contrast < 10 or alpha[:8, x:x+16].min() < 250:
            continue
        best = None
        for y in range(reach // 8, reach // 4 + 1):
            lo, hi = max(0, x-y//2), min(gray.shape[1]-16, x+y//2)
            windows = np.lib.stride_tricks.sliding_window_view(gray[y:y+8, lo:hi+16], (8,16))[0]
            errors = np.abs(windows - ref).mean(axis=(1,2))
            idx = int(np.argmin(errors))
            score = float(errors[idx])
            if best is None or score < best[0]:
                best = (score, (lo+idx-x)*4, y*4)
        error, shift, period = best
        trust = np.clip(1-error/min(27., .55*contrast), 0, 1)
        if trust <= .12 or alpha[period//4:period//4+8, x+shift//4:x+shift//4+16].min() < 250:
            continue
        for row in range(min(depth, period)):
            distance = row+1
            pos = start-round(distance*shift/period)
            left, right = max(0, pos), min(w, pos+64)
            if left >= right:
                continue
            xs = np.arange(left,right)
            tx = np.clip(xs+shift,0,w-1)
            patch = source[period-distance, tx]
            taper = np.minimum(1, np.minimum(xs-pos+1,pos+64-xs)/16.)
            mix = taper*(patch[:,3]/255.)*(source[0,np.clip(xs-pos+start,0,w-1),3]/255.)
            fade = min(1., (period-distance)/max(1.,period*.42))
            weight = mix*trust*fade
            total[row,left:right] += patch[:,:3]*weight[:,None]
            weights[row,left:right] += weight
            np.maximum(confidence[row,left:right], min(1.,trust*2)*mix*fade, out=confidence[row,left:right])
    if np.count_nonzero(confidence[0] > .4) < 32:
        return False
    # The sampler can redraw these hints. Canvas pixels and the result mask stay independent.
    corrected = total / np.maximum(weights[...,None],1e-6)
    band[:] = np.rint(band + (corrected-band)*confidence[...,None]).clip(0,255).astype(np.uint8)
    return True


def outpaint_guide(source, guide, left, top):
    pixels = np.array(guide)
    original = np.asarray(source.convert("RGBA"))
    w, h = source.size
    columns = original.swapaxes(0, 1)
    guided = [
        guide_outpaint_edge(original, pixels[:top, left:left+w][::-1]),
        guide_outpaint_edge(original[::-1], pixels[top+h:, left:left+w]),
        guide_outpaint_edge(columns, pixels[top:top+h, :left].swapaxes(0, 1)[::-1]),
        guide_outpaint_edge(columns[::-1], pixels[top:top+h, left+w:].swapaxes(0, 1)),
    ]
    return Image.fromarray(pixels) if any(guided) else None


def outpaint_layer(source, patch, padding):
    """Match the first generated pixels to the source, fading only into the extension."""
    src = np.asarray(source.convert("RGBA"))
    original = np.asarray(patch.convert("RGBA"))
    dst = original.copy()
    h, w = src.shape[:2]
    x0, y0 = padding["left"], padding["top"]
    x1, y1 = x0 + w, y0 + h
    height, width = dst.shape[:2]
    # Sample from the unmodified boundary even where adjacent strips meet at a corner.
    radius = max(4, min(32, round(min(w, h) / 32)))
    def blend_strip(left, top, right, bottom):
        if left >= right or top >= bottom:
            return
        y, x = np.ogrid[top:bottom, left:right]
        sx, sy = np.clip(x - x0, 0, w - 1), np.clip(y - y0, 0, h - 1)
        dx, dy = x - x0 - sx, y - y0 - sy
        nx, ny = np.sign(dx), np.sign(dy)
        edge = src[sy, sx].astype(np.float32)
        inner = src[np.clip(sy - ny, 0, h - 1), np.clip(sx - nx, 0, w - 1)].astype(np.float32)
        slope = np.clip(edge[..., :3] - inner[..., :3], -8, 8) * (inner[..., 3:] / 255)
        target = edge[..., :3] + slope
        anchor = original[sy + y0 + ny, sx + x0 + nx, :3]
        shift = np.clip(target - anchor, -64, 64)
        rgb = dst[top:bottom, left:right, :3]
        # If the generated texture already crossed the target tone, leave it alone.
        delta = np.sign(shift) * np.minimum(abs(shift), np.maximum(0, (target - rgb) * np.sign(shift)))
        distance = np.hypot(dx, dy) - 1
        # Fine edge details should die out quickly: carrying a leaf tip or ink line
        # unchanged across the whole band produces a horizontal/vertical streak.
        axis = 1 if bottom <= y0 or top >= y1 else 0
        smooth = np.swapaxes(delta, axis, 0)
        window = min(15, radius * 2 + 1)
        extended = np.pad(smooth, ((window // 2, window // 2), (0, 0), (0, 0)), mode="edge")
        sums = np.cumsum(extended, axis=0, dtype=np.float64)
        sums = np.concatenate((np.zeros_like(sums[:1]), sums))
        low = np.swapaxes((sums[window:] - sums[:-window]) / window, 0, axis)
        detail = np.exp(-distance[..., None] / 3)
        delta = low + (delta - low) * detail
        fade = np.clip(1 - distance / radius, 0, 1)
        weight = (fade * fade * (3 - 2 * fade))[..., None] * edge[..., 3:] / 255
        rgb[:] = np.rint(np.clip(rgb + delta * weight, 0, 255))

    left, right = max(0, x0 - radius), min(width, x1 + radius)
    blend_strip(left, max(0, y0 - radius), right, y0)
    blend_strip(left, y1, right, min(height, y1 + radius))
    blend_strip(left, y0, x0, y1)
    blend_strip(x1, y0, right, y1)
    dst[..., 3] = 255
    dst[y0:y1, x0:x1] = 0
    return Image.fromarray(dst)


def capture_images(store, job_id, images):
    job = store.job(job_id)
    request = job["request"]
    if request["mode"] == "enhance":
        raise ToolError("JOB_KIND", "Image result cannot finish a text request")
    x, y, width, height = request["region"]
    crop_asset = request.get("crop_asset") if request["mode"] == "selection" else None
    source_crop = store.image(crop_asset) if crop_asset and request.get("mask_asset") else None
    results = []
    outpaint_source = store.image(request["source_asset"]) if request["mode"] == "outpaint" else None
    for image in images[:4]:
        raw = store.put_image(image)["asset"]
        if request['mode'] == 'lettering':
            patch, clipped = lettering.finish(image, request['lettering'])
            glyph_rect = None
            if request.get('preserved_lettering_asset'):
                patch, clipped, glyph_rect = lettering.compose_preserved_bubble(image, store.image(request['preserved_lettering_asset']), request['lettering'])
            result = store.put_image(patch)
            result.update(raw_asset=raw, edge_clipped=clipped, preserved_lettering_asset=request.get('preserved_lettering_asset'), glyph_rect=glyph_rect, **lettering.placement(request, patch.size))
            results.append(result)
            continue
        patch = image.convert("RGBA").resize((width, height), Image.Resampling.LANCZOS)
        layer_asset = None
        if request["mode"] == "outpaint":
            patch = outpaint_layer(outpaint_source, patch, request["padding"])
        elif request.get("mask_asset"):
            mask = store.image(request["mask_asset"]).getchannel("R")
            if mask.size != patch.size:
                raise ToolError("MASK_SIZE", "Stored selection mask does not match the generation region")
            if source_crop is not None:
                patch = restore_selection_colors(source_crop, patch, mask)
            if request["mode"] == "selection":
                # The editor applies the editable mask to the corrected RGB.
                # The preview and auto-save use the masked copy below.
                layer_asset = store.put_image(patch.convert("RGB"))["asset"]
            patch.putalpha(mask)
        if request['mode'] == 'manga':
            patch.putalpha(store.image(request['source_asset']).getchannel('A'))
            generated = store.put_image(patch)['asset']
            result = store_finish(store, patch, request['manga_settings'], generated)
        else:
            result = store.put_image(patch)
        if layer_asset:
            result["layer_asset"] = layer_asset
        result.update(raw_asset=raw, x=x, y=y, w=width, h=height)
        results.append(result)
    from .output_saving import save_candidates
    try:
        if not request.get("preview_only"):
            save_candidates(store,job,results)
    except Exception as error:
        return store.finish_job(job_id, results=results, error=f'Image output save failed: {error}')
    return store.finish_job(job_id, results=results)
