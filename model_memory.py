"""GPU offload for models actually used by this editor. Called on the Comfy worker."""
from weakref import WeakValueDictionary


# Track the underlying module so cached patcher clones are recognized without
# holding the weights in memory. Keys include the project and the loader name.
_used = WeakValueDictionary()


def supported():
    try:
        from comfy import model_management as mm
    except ImportError:
        return False
    return callable(getattr(mm, 'unload_model_and_clones', None))


def release(project_id, names):
    from comfy import model_management as mm
    targets = [_used.get((project_id, role, name)) for role, name in names.items() if name]
    for patcher in mm.loaded_models():
        if patcher is not None and any(target is not None and patcher.model is target for target in targets):
            mm.unload_model_and_clones(patcher, unload_additional_models=False, all_devices=True)


def remember(job, **handles):
    config = job['request'].get('config', {})
    names = {}
    for role, handle in handles.items():
        name = config.get(role)
        if handle is None or not name:
            continue
        patcher = handle if role == 'unet_name' else handle.patcher
        _used[job['project_id'], role, name] = patcher.model
        names[role] = name
    if names and job['request'].get('unload_after_generation'):
        release(job['project_id'], names)
