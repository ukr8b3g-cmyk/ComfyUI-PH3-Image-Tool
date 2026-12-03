"""Check applied editor settings across close, reload, and project switches in Chromium."""
import tempfile
from pathlib import Path

from PIL import Image
from playwright.sync_api import expect, sync_playwright

from browser_modules import launch_browser
from browser_smoke import BRIDGE, MODELS, Harness, ROOT, bundle_modules
from support import document, load, schema


output_locations = load('output_locations')
TEST_URL = 'http://ph3-test.invalid/settings-test'


def check(browser, directory):
    output = directory / 'output'
    custom = directory / 'custom'
    output.mkdir()
    custom.mkdir()
    downloads, previews = [], []
    setups = []

    class SettingsHarness(Harness):
        def rpc(self, op, path, data=None):
            if path == '/cutout/runtime/setup' and op == 'post':
                assert data['confirmed'] is True
                setups.append(True)
                return {'value': {'onnx_available': True}}
            if path == '/cutout/model/download' and op == 'post':
                assert data['confirmed'] is True
                downloads.append(data.get('method', 'isnet'))
                return {'value': {'model_available': True}}
            if path == '/process' and op == 'post' and data['action'] == 'remove_background':
                previews.append(data['method'])
                return {'value': {'asset': data['asset']}}
            if path == '/output/locations':
                value = ({'default': str(output), 'locations': []} if op == 'get'
                         else output_locations.choose(self.store, data['path']))
                if op == 'get' and self.store.root.joinpath('output_locations.json').exists():
                    value['locations'] = [{'id': key, 'path': folder}
                                          for key, folder in output_locations._read(self.store).items()]
                return {'value': value}
            if path == '/output/folders':
                return {'value': output_locations.folders(data['path'])}
            return super().rpc(op, path, data)

    models = {**MODELS, 'cutout': {'onnx_available': False, 'runtime_setup_on_confirmation': True, 'model_available': False,
                                 'inspyrenet_available': False}}
    harness = SettingsHarness(directory / 'store', models)
    saved = harness.store.create(document(128, 96))
    other = harness.store.create(document(160, 128))
    context = browser.new_context()
    page = context.new_page()
    page.expose_function('ph3TestRPC', harness.rpc)
    page.route(TEST_URL, lambda route: route.fulfill(
        content_type='text/html',
        body='<meta charset="utf-8"><link data-ph3-tool><style>' +
             (ROOT / 'web/style.css').read_text(encoding='utf8') + '</style><body></body>'))
    module = bundle_modules(page)
    # Use the browser's real localStorage, so settings must survive navigation.
    bridge = '\n'.join(line for line in BRIDGE.splitlines()
                       if not line.startswith("Object.defineProperty(window,'localStorage'"))

    def launch(project=None):
        page.goto(TEST_URL)
        page.evaluate('(id)=> window.ph3TestProject=id', project)
        page.evaluate('async MODULE_URL=>{' + bridge + '}', module)

    top = page.locator('.ph3-top')

    def settings():
        top.locator('[data-i18n=settings]').click()
        return page.locator('.ph3-modal').last

    launch(saved['id'])
    modal = settings()
    modal.locator('button[data-i18n=chooseFolder]').click()
    picker = page.locator('.ph3-folder-dialog')
    picker.locator('input').fill(str(custom))
    picker.locator('input').press('Enter')
    expect(picker.locator('button[data-i18n=useFolder]')).to_be_enabled()
    picker.locator('button[data-i18n=useFolder]').click()
    expect(picker).to_have_count(0)
    modal.locator('[data-i18n-label=outputSubfolder]').fill('illustrations')
    modal.locator('[data-i18n-label=theme]').select_option('light')
    modal.locator('[data-i18n-label=title]').fill('Unsaved title')
    modal.locator('.ph3-modal-actions button.primary').click()
    expect(modal.locator('.ph3-output-path')).to_contain_text(str(custom))
    modal.locator('[data-ph3-close]').click()
    top.locator('button[data-i18n=close]').click()
    page.locator('button[data-i18n=discardAndClose]').click()
    expect(top).to_have_count(0)
    assert harness.store.read(saved['id']) == saved

    launch(saved['id'])
    modal = settings()
    expect(modal.locator('.ph3-output-path')).to_contain_text(str(custom))
    expect(modal.locator('[data-i18n-label=outputSubfolder]')).to_have_value('illustrations')
    expect(modal.locator('[data-i18n-label=theme]')).to_have_value('light')
    expect(modal.locator('[data-i18n-label=title]')).to_have_value(saved['document']['title'])
    assert not page.locator('.ph3-recovery-modal').count()

    launch(other['id'])
    modal = settings()
    expect(modal.locator('.ph3-output-path')).to_contain_text(str(output))
    expect(modal.locator('[data-i18n-label=theme]')).to_have_value('dark')

    launch()
    modal = settings()
    expect(modal.locator('.ph3-output-path')).to_contain_text(str(custom))
    expect(modal.locator('[data-i18n-label=outputSubfolder]')).to_have_value('illustrations')
    modal.locator('[data-ph3-close]').click()
    top.locator('button[data-i18n=newProject]').click()
    page.locator('.ph3-new-project button[data-i18n=create]').click()
    expect(page.locator('.ph3-new-project')).to_have_count(0)
    modal = settings()
    expect(modal.locator('.ph3-output-path')).to_contain_text(str(custom))

    harness.store.save(saved['id'], saved['document'], saved['revision'])
    launch(saved['id'])
    modal = settings()
    expect(modal.locator('.ph3-output-path')).to_contain_text(str(output))
    photo = document(128, 96)
    asset = harness.store.put_image(Image.new('RGBA', (128, 96), '#426e32'))['asset']
    photo['layers'] = [{'id': schema.uid(), 'type': 'image', 'asset': asset, 'name': 'Source',
                        'x': 0, 'y': 0, 'w': 128, 'h': 96, 'opacity': 1, 'visible': True}]
    cutout_id = harness.store.create(photo)['id']

    def cutout():
        page.locator('.ph3-left button[data-i18n=cutout]').click()
        return page.locator('.ph3-cutout-modal select').first

    launch(cutout_id)
    methods = cutout()
    expect(methods).to_have_value('inspyrenet')
    assert methods.locator('option').evaluate_all('items=>items.map(o=>o.value)') == [
        'inspyrenet', 'isnet', 'color', 'selection']
    methods.select_option('isnet')
    expect(page.locator('.ph3-modal')).to_have_count(1)
    page.locator('.ph3-cutout-modal [data-ph3-close]').click()
    top.locator('button[data-i18n=close]').click()
    page.locator('button[data-i18n=discardAndClose]').click()
    launch(cutout_id)
    methods = cutout()
    expect(methods).to_have_value('isnet')
    expect(page.locator('.ph3-modal')).to_have_count(1)
    panel = page.locator('.ph3-cutout-modal')
    refresh = panel.locator('.ph3-modal-actions [data-tone=blue]')
    confirm = page.locator('.ph3-modal').last
    completed = []
    for name in ('isnet', 'inspyrenet'):
        methods.select_option(name)
        refresh.click()
        confirm.locator('[data-ph3-close]').click()
        expect(page.locator('.ph3-modal')).to_have_count(1)
        assert downloads == previews == completed
        assert len(setups) == int(bool(completed))
        refresh.click()
        confirm.locator('.ph3-modal-actions button.primary').click()
        expect(panel.locator('.ph3-modal-actions button.primary')).to_be_enabled()
        completed.append(name)
        assert len(setups) == 1
        assert downloads == previews == completed
        refresh.click()
        expect(panel.locator('.ph3-modal-actions button.primary')).to_be_enabled()
        assert downloads == previews == completed
    context.close()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as temp, sync_playwright() as p:
        browser = launch_browser(p)
        check(browser, Path(temp))
        browser.close()
        print('Applied output folder, subfolder and theme survive close/reload and new projects. Saved revisions and edits stay isolated. Cutout starts with InSPyReNet and remembers ISNet without prompting to download.')
