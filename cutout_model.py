"""Download a selected cutout model only after confirmation."""
from pathlib import Path
import hashlib
import os
import tempfile
import threading
from typing import NamedTuple
from urllib.request import urlopen
from .schema import ToolError

class ModelFile(NamedTuple):
    label: str
    filename: str
    url: str
    size: int
    sha256: str


MODELS = {
    'isnet': ModelFile('ISNet', 'isnet-general-use.onnx',
                       'https://github.com/danielgatis/rembg/releases/download/v0.0.0/isnet-general-use.onnx',
                       178648008, '60920e99c45464f2ba57bee2ad08c919a52bbf852739e96947fbb4358c0d964a'),
    'inspyrenet': ModelFile('InSPyReNet', 'inspyrenet_base.onnx',
                           'https://github.com/yashmishra12/inspyrenet-onnx/releases/download/v1.0.0/inspyrenet_base.onnx',
                           395399874, '31b7b16a77407d0c4a0d00c6c0e2790a53dacf8c0baf0eaa8ab0cc094951d016'),
}
_lock = threading.Lock()


def model_file(method):
    if not isinstance(method, str) or method not in MODELS:
        raise ToolError('INVALID_METHOD', 'Unknown AI cutout method')
    return MODELS[method]


def status(path, method='isnet'):
    model = model_file(method)
    return {'model': model.filename, 'model_available': Path(path).is_file(),
            'bytes': model.size, 'source': model.url, 'destination': 'ComfyUI/models/rembg/' + model.filename}


def download(path, confirmed=False, method='isnet'):
    model = model_file(method)
    if confirmed is not True:
        raise ToolError('CONSENT_REQUIRED', f'Confirm the {model.label} model download first.', 403)
    path=Path(path)
    with _lock:
        if path.is_file():return status(path, method)
        path.parent.mkdir(parents=True,exist_ok=True)
        temp=None
        try:
            with tempfile.NamedTemporaryFile(dir=path.parent,prefix=f'.{method}-',suffix='.part',delete=False) as f:
                temp=Path(f.name);digest=hashlib.sha256();length=0
                with urlopen(model.url,timeout=60) as response:
                    while True:
                        block=response.read(1024*1024)
                        if not block:break
                        length+=len(block)
                        if length>model.size:raise ValueError('Model size exceeds expected size')
                        f.write(block);digest.update(block)
            if length!=model.size or digest.hexdigest()!=model.sha256:raise ValueError('Model checksum mismatch')
            os.replace(temp,path);return status(path, method)
        except Exception as error:
            raise ToolError('MODEL_DOWNLOAD_FAILED', f'{model.label} download failed or checksum did not match. Retry the download.', 502) from error
        finally:
            if temp is not None:temp.unlink(missing_ok=True)
