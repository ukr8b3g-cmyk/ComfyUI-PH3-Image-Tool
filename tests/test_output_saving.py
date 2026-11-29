import sys,tempfile,types,unittest
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from support import load,storage,document,generation
o=load('output_saving')
class OutputTests(unittest.TestCase):
 def test_defaults_and_invalid_directories(self):
  self.assertEqual(o.options({}),{'enabled':True,'directory':'','quality':80})
  for name in ['../outside','D:/outside','/outside','a/../b','a//b']:
   with self.assertRaises(Exception):o.options({'save_image_directory':name})
   self.assertEqual(o.options({'save_image_directory':name,'save_generated_images':False})['directory'],'')
 def test_final_result_saves_webp_without_save_image_node_and_keeps_alpha(self):
  for enabled in [True,False]:
   with tempfile.TemporaryDirectory() as t:
    store=storage.Store(Path(t)/'store');rec=store.create(document(8,8));job=store.create_job(rec['id'],{'mode':'full','region':[0,0,8,8],'output_save':{'enabled':enabled,'directory':'pictures','quality':80}})
    out=Path(t)/'output';paths=types.SimpleNamespace(get_output_directory=lambda:str(out));img=Image.new('RGBA',(8,8),(230,20,10,120))
    with patch.dict(sys.modules,{'folder_paths':paths}):finished=generation.capture_images(store,job['id'],[img])
    self.assertEqual(finished['status'],'succeeded');self.assertEqual(len(finished['results']),1)
    files=list(out.rglob('*.webp'))
    self.assertEqual(len(files),1 if enabled else 0)
    if enabled:
     with Image.open(files[0]) as saved:self.assertEqual(saved.format,'WEBP');self.assertEqual(saved.getchannel('A').getextrema(),(120,120))
     self.assertEqual(files[0].name,Path(finished['results'][0]['saved_image']).name)
 def test_save_failures_keep_internal_generation_candidate(self):
  with tempfile.TemporaryDirectory() as t:
   store=storage.Store(Path(t)/'store');rec=store.create(document(8,8));blocked=Path(t)/'blocked';blocked.write_text('keep')
   job=store.create_job(rec['id'],{'mode':'full','region':[0,0,8,8],'output_save':{'enabled':True,'directory':'','quality':80}})
   with patch.dict(sys.modules,{'folder_paths':types.SimpleNamespace(get_output_directory=lambda:str(blocked))}), patch.object(store,'_json',wraps=store._json) as writes:
    captured=generation.capture_images(store,job['id'],[Image.new('RGB',(8,8))])
   writes.assert_called_once()
   self.assertEqual(captured['status'],'succeeded')
   self.assertIn('save failed',writes.call_args.args[1]['error'])
   done=store.job(job['id']);self.assertEqual(done['status'],'succeeded');self.assertEqual(len(done['results']),1);self.assertIn('save failed',done['error'])
   self.assertEqual(blocked.read_text(),'keep')
 def test_selection_auto_save_writes_full_canvas_with_placed_result(self):
  with tempfile.TemporaryDirectory() as t:
   store=storage.Store(Path(t)/'store');rec=store.create(document(64,48))
   source=Image.new('RGBA',(64,48),(40,180,30,255));source.putpixel((0,0),(0,0,0,0))
   mask=Image.new('L',(16,16),255);mask.putpixel((1,1),0)
   job=store.create_job(rec['id'],{'mode':'selection','region':[24,16,16,16],
      'source_asset':store.put_image(source)['asset'],'mask_asset':store.put_image(mask)['asset'],
      'output_save':{'enabled':True,'directory':'','quality':80}})
   out=Path(t)/'output';paths=types.SimpleNamespace(get_output_directory=lambda:str(out))
   with patch.dict(sys.modules,{'folder_paths':paths}):
    result=generation.capture_images(store,job['id'],[Image.new('RGB',(32,32),'red')])['results'][0]
   self.assertEqual(store.image(result['asset']).size,(16,16))
   with Image.open(out/result['saved_image']) as saved:
    self.assertEqual(saved.size,source.size);self.assertEqual(saved.getpixel((0,0))[3],0)
    self.assertGreater(saved.getpixel((10,10))[1],150)
    self.assertGreater(saved.getpixel((32,24))[0],200)
 def test_outpaint_preview_writes_only_on_confirmation(self):
  with tempfile.TemporaryDirectory() as t:
   store=storage.Store(Path(t)/'store');rec=store.create(document(64,48))
   source=store.put_image(Image.new('RGB',(64,48),'navy'))['asset']
   job=store.create_job(rec['id'],dict(mode='outpaint',preview_only=True,source_asset=source,
        region=[0,0,64,64],padding=dict(left=0,right=0,top=10,bottom=6),
        output_save=dict(enabled=True,directory='',quality=80)))
   out=Path(t)/'output'
   with patch.dict(sys.modules,{'folder_paths':types.SimpleNamespace(get_output_directory=lambda:str(out))}):
    finished=generation.capture_images(store,job['id'],[Image.new('RGB',(64,64),'yellow')])
    self.assertFalse(list(out.rglob('*.webp')))
    self.assertNotIn('saved_image',finished['results'][0])
    for _ in range(2):
     accepted=store.mark_job(job['id'],dict(accept_outpaint_preview=True))
     self.assertTrue(accepted['outpaint_accepted'])
    self.assertEqual(len(list(out.rglob('*.webp'))),1)
    with Image.open(out/accepted['results'][0]['saved_image']) as saved:
     self.assertEqual(saved.size,(64,64))
 def test_existing_files_are_never_overwritten(self):
  with tempfile.TemporaryDirectory() as t:
   store=storage.Store(Path(t)/'store');asset=store.put_image(Image.new('RGB',(8,8)))['asset'];job={'id':'job','request':{'output_save':{'enabled':True,'directory':'','quality':80}}}
   for _ in range(2):o.save_candidates(store,job,[{'asset':asset}],Path(t)/'out')
   self.assertEqual(len(list((Path(t)/'out').glob('*.webp'))),2)
