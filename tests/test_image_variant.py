import tempfile
import unittest
from pathlib import Path

from PIL import Image
from support import MODELS, NODE_NAMES, document, generation, schema, storage


class VariantTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = storage.Store(Path(folder.name))
        self.project = self.store.create(document())
        job, self.graph = self.prepare(self.project, {'mode': 'new'})
        self.parent = self.store.finish_job(job['id'], results=[{'asset': self.store.put_image(Image.new('RGB', (128, 96)))['asset']}])

    def prepare(self, project, payload, models=MODELS):
        return generation.prepare_job(self.store, project['id'], {'revision': project['revision'], **payload}, models, NODE_NAMES)

    def test_ph3_variant_keeps_the_saved_graph_and_seed_preference(self):
        job, graph = self.prepare(self.project, {'mode': 'variant', 'variant_of': self.parent['id']})
        self.assertNotEqual(job['request']['config']['seed'], self.parent['request']['config']['seed'])
        self.assertEqual(graph['8']['inputs']['noise_seed'], job['request']['config']['seed'])
        self.assertEqual(graph['90']['inputs']['job_id'], job['id'])
        graph['8'] = self.graph['8']
        graph['90'] = self.graph['90']
        self.assertEqual(graph, self.graph)
        self.assertEqual(self.store.job(self.parent['id']), self.parent)
        self.assertEqual(self.store.read(self.project['id']), self.project)

    def test_wrong_project_unfinished_job_and_missing_models_are_rejected_before_creation(self):
        other = self.store.create(document())
        unfinished, _ = self.prepare(self.project, {'mode': 'new'})
        for project, parent, catalog, code in (
            (other, self.parent, MODELS, 'INVALID_VARIANT'),
            (self.project, unfinished, MODELS, 'INVALID_VARIANT'),
            (self.project, self.parent, {**MODELS, 'vae': []}, 'MISSING_MODEL'),
            (self.project, self.parent, {**MODELS, 'samplers': []}, 'MISSING_SAMPLER'),
        ):
            with self.subTest(code=code, project=project['id']):
                count = len(self.store.jobs(project['id']))
                with self.assertRaises(schema.ToolError) as raised:
                    self.prepare(project, {'mode': 'variant', 'variant_of': parent['id']}, catalog)
                self.assertEqual(raised.exception.code, code)
                self.assertEqual(len(self.store.jobs(project['id'])), count)
