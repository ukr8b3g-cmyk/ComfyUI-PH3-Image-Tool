import hashlib,io,tempfile,unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
import sys
import numpy as np
from PIL import Image
from aiohttp import web
from aiohttp.test_utils import TestClient,TestServer
from support import load,storage
m=load('cutout_model');api=load('api')
class DownloadTests(unittest.TestCase):
 def test_no_consent_does_not_touch_disk_or_network(self):
  with tempfile.TemporaryDirectory() as t,patch.object(m,'urlopen') as network:
   p=Path(t)/'models/model.onnx'
   for consent in [False,None,'true',1]:
    with self.assertRaises(Exception):m.download(p,consent)
   self.assertFalse(p.parent.exists());network.assert_not_called()
 def test_existing_model_is_reused_without_network(self):
  with tempfile.TemporaryDirectory() as t,patch.object(m,'urlopen') as network:
   p=Path(t)/'model.onnx';p.write_bytes(b'existing');self.assertTrue(m.download(p,True)['model_available']);self.assertEqual(p.read_bytes(),b'existing');network.assert_not_called()
 def test_verified_download_is_atomic_and_partial_is_removed(self):
  data=b'test model'
  for method,model in m.MODELS.items():
   test_model=model._replace(size=len(data),sha256=hashlib.sha256(data).hexdigest())
   with self.subTest(method=method),tempfile.TemporaryDirectory() as t,patch.dict(m.MODELS,{method:test_model}),patch.object(m,'urlopen',return_value=io.BytesIO(data)) as network:
    p=Path(t)/model.filename
    self.assertTrue(m.download(p,True,method)['model_available'])
    network.assert_called_once_with(model.url,timeout=60)
    self.assertEqual(p.read_bytes(),data);self.assertEqual(list(Path(t).glob('*.part')),[])
 def test_bad_or_interrupted_download_never_installs_partial_file(self):
  for payload in [b'bad',b'x'*20]:
   with tempfile.TemporaryDirectory() as t,patch.dict(m.MODELS,{'isnet':m.MODELS['isnet']._replace(size=10)}),patch.object(m,'urlopen',return_value=io.BytesIO(payload)):
    p=Path(t)/'model.onnx'
    with self.assertRaises(Exception):m.download(p,True)
    self.assertFalse(p.exists());self.assertEqual(list(Path(t).iterdir()),[])
class RouteTests(unittest.IsolatedAsyncioTestCase):
 async def test_runtime_setup_requires_consent_and_reuses_available_provider(self):
  routes=web.RouteTableDef()
  api.register_routes(routes)
  app=web.Application()
  app.add_routes(routes)
  path='/ph3_image_tool/cutout/runtime/setup'
  async with TestClient(TestServer(app)) as client:
   with patch.object(api.cutout_runtime,'onnx_available',return_value=True), patch.object(api.cutout_runtime.subprocess,'run') as install:
    for consent in (None,False,1,'true'):
     self.assertEqual((await client.post(path,json={'confirmed':consent})).status,403)
    self.assertEqual((await client.post(path,json={'confirmed':True},headers={'Origin':'https://other.example'})).status,403)
    self.assertEqual(await (await client.post(path,json={'confirmed':True})).json(),{'onnx_available':True})
    install.assert_not_called()

 async def test_consent_and_origin_required_and_status_is_read_only(self):
  with tempfile.TemporaryDirectory() as t:
   p=Path(t)/'model.onnx';routes=web.RouteTableDef();api.register_routes(routes,lambda:storage.Store(Path(t)/'store'),lambda:{},lambda:[],lambda:p)
   app=web.Application();app.add_routes(routes)
   async with TestClient(TestServer(app)) as client:
    with patch.object(m,'urlopen') as network:
     self.assertEqual((await client.get('/ph3_image_tool/cutout/model')).status,200)
     self.assertEqual((await client.post('/ph3_image_tool/cutout/model/download',json={})).status,403)
     self.assertEqual((await client.post('/ph3_image_tool/cutout/model/download',json={'confirmed':True},headers={'Origin':'https://other.example'})).status,403)
     self.assertFalse(p.exists());network.assert_not_called()

 async def test_inspyrenet_status_download_and_process_use_the_second_model(self):
  with tempfile.TemporaryDirectory() as t:
   directory=Path(t); default=directory/'custom-isnet.onnx';default.touch()
   store=storage.Store(directory/'store');routes=web.RouteTableDef()
   api.register_routes(routes,lambda:store,lambda:{},lambda:[],lambda:default)
   app=web.Application();app.add_routes(routes)
   method='inspyrenet';model=m.MODELS[method];model_path=directory/model.filename
   source=Image.new('RGBA',(8,8),'red');asset=store.put_image(source)['asset']
   async with TestClient(TestServer(app)) as client:
    base='/ph3_image_tool/cutout/model'
    self.assertTrue((await (await client.get(base)).json())['model_available'])
    state=await (await client.get(base+'?method=inspyrenet')).json()
    self.assertEqual((state['model'],state['model_available'],state['source']), (model.filename,False,model.url))
    with patch.object(m,'urlopen') as network:
     self.assertEqual((await client.post(base+'/download',json={'method':method})).status,403)
     self.assertEqual((await client.get(base+'?method=../invalid')).status,400)
     network.assert_not_called()
    payload=b'local test graph'
    info=model._replace(size=len(payload),sha256=hashlib.sha256(payload).hexdigest())
    with patch.dict(m.MODELS,{method:info}),patch.object(m,'urlopen',return_value=io.BytesIO(payload)):
     self.assertEqual((await client.post(base+'/download',json={'method':method,'confirmed':True})).status,200)
    self.assertEqual((default.read_bytes(),model_path.read_bytes()),(b'',payload))
    with patch.object(api,'onnx_cutout',return_value=source) as infer:
     response=await client.post('/ph3_image_tool/process',json={'asset':asset,'action':'remove_background','method':method})
     self.assertEqual(response.status,200);self.assertEqual(infer.call_args.args[1:],(model_path,method))


class InSPyReNetProcessingTests(unittest.TestCase):
    def test_input_normalization_and_soft_mask_preserve_source_alpha(self):
        processing = load('processing')
        runtime = MagicMock()
        session = runtime.InferenceSession.return_value
        feed = MagicMock()
        feed.name, feed.shape = 'input', [1, 3, 2, 2]
        session.get_inputs.return_value = [feed]
        session.run.return_value = [np.array([[[[0, 0.25], [0.5, 1]]]], dtype=np.float32)]
        source = Image.new('RGBA', (2, 2), (100, 60, 20, 255))
        source.putpixel((0, 1), (100, 60, 20, 0))
        source.putpixel((1, 1), (100, 60, 20, 77))
        with tempfile.TemporaryDirectory() as t:
            path = Path(t) / 'test.onnx'
            path.touch()
            with patch.object(processing, 'onnx_available', return_value=True), patch.dict(sys.modules, onnxruntime=runtime):
                result = processing.onnx_cutout(source, path, 'inspyrenet')
        tensor = session.run.call_args.args[1]['input']
        self.assertEqual(tensor.shape, (1, 3, 2, 2))
        self.assertEqual(tensor.dtype, np.float32)
        expected = (np.array([100, 60, 20]) / 255 - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]
        np.testing.assert_allclose(tensor[0, :, 0, 0], expected, atol=1e-6)
        self.assertEqual(result.convert('RGB').tobytes(), source.convert('RGB').tobytes())
        self.assertEqual(result.getchannel('A').tobytes(), bytes([0, 63, 0, 77]))
