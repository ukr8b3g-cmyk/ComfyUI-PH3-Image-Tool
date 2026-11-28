"""Exercise the local Studio and its real HTTP/storage/compositing paths. Only inference is simulated."""
import argparse
import asyncio
import base64
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile

from aiohttp import web
import numpy as np
from PIL import Image, ImageDraw
from playwright.async_api import async_playwright, expect

from browser_modules import launch_browser
from support import ROOT, NATIVE_MODELS, schema, storage

sys.path.insert(0, str(ROOT / 'tools'))
import dev_server


def image_layer(asset, width, height, **kwargs):
    return dict(id=schema.uid(), type='image', asset=asset, x=0, y=0, w=width, h=height,
                visible=True, opacity=1, **kwargs)


def fixture(store, *, blank=False):
    size = (160, 120)
    doc = schema.default_document(*size)
    catalog = NATIVE_MODELS
    doc['settings'].update(locale_mode='en' if blank else 'ja', auto_apply=blank, output_preferences_version=1,
                           random_seed=False, save_generated_images=False, feather=0, seed='42',
                           model_engine='minimax_h3_image', h3_image_unet_name=catalog['diffusion_models'][0],
                           h3_image_clip_name=catalog['text_encoders'][0], h3_image_vae_name=catalog['vae'][0])
    doc['prompt']['original'] = 'A landscape' if blank else 'タイヤを浮き輪に変更'
    if not blank:
        base = store.put_image(Image.new('RGB', size, '#78898f'))['asset']
        overlay = Image.new('RGBA', size)
        ImageDraw.Draw(overlay).rectangle((78, 47, 96, 62), fill=(246, 107, 31, 150))
        mask = Image.new('L', size)
        ImageDraw.Draw(mask).ellipse((45, 30, 113, 88), fill=255)
        ImageDraw.Draw(mask).ellipse((73, 48, 85, 60), fill=0)
        doc['layers'] = [image_layer(base, *size), image_layer(store.put_image(overlay)['asset'], *size, decoration=True)]
        doc['selection_asset'] = store.put_image(mask)['asset']
        doc['references'] = [dict(asset=base, role='color only')]
    return store.create(doc)


async def canvas_image(locator):
    data = await locator.evaluate("c=>c.toDataURL('image/png').split(',')[1]")
    return np.array(Image.open(BytesIO(base64.b64decode(data))).convert('RGBA'))


async def save(page, store, project):
    revision = store.read(project)['revision']
    await page.locator('.ph3-top [data-i18n=save]').click()
    await page.wait_for_function('r=>window.ph3Applied?.revision>r', arg=revision)
    saved = store.read(project)['document']
    return np.array(store.image(saved['composite_asset'])), saved


async def adjust(page, panel, feather, color):
    await panel.locator('[data-i18n=selectionBlend]').click()
    dialog = page.locator('.ph3-selection-blend')
    for field, value in zip(await dialog.locator('input[type=number]').all(), (feather, color), strict=True):
        await field.fill(str(value))
        await field.press('Tab')
    apply = dialog.locator('.ph3-modal-actions button.primary')
    await expect(apply).to_be_enabled()
    await apply.click()
    await expect(dialog).to_have_count(0)


def outside_changes(original, result, selected):
    outside = np.asarray(selected) == 0
    return {'outside_pixels': int(outside.sum()),
            'outside_rgba_changed': int(np.any(original[outside] != result[outside], axis=1).sum())}


async def open_editor(browser, url, project, errors, *, narrow=False):
    page = await browser.new_page(viewport=dict(width=1040 if narrow else 1440, height=900))
    page.on('pageerror', lambda error: errors.append(str(error)))
    await page.goto(url + '/?project=' + project)
    await page.wait_for_function('!!window.ph3Harness')
    return page, page.locator('[data-panel=generate]')


async def selection_flow(browser, url, store, queues, errors, output):
    project = fixture(store)['id']
    page, panel = await open_editor(browser, url, project, errors)
    button = panel.locator('[data-i18n=generate]')
    modes = panel.locator('[data-i18n-label=mode]')
    remove = panel.locator('[data-i18n=removeFill]')
    text = panel.get_by_role('textbox', name='原文')
    for mode, name in [('new', '新規画像を生成'), ('full', '画像全体を生成'), ('auto', '選択部分を生成')]:
        await modes.select_option(mode)
        await expect(button).to_have_accessible_name(name)
        assert await remove.is_visible() == (mode == 'auto')
    # Clicking the preset must not combine an old replacement instruction with removal.
    await remove.click()
    assert '浮き輪' not in await text.input_value()
    await page.locator('.ph3-top [data-i18n=undo]').click()
    await expect(text).to_have_value('タイヤを浮き輪に変更')
    await text.evaluate('field=>{field.focus();field.setSelectionRange(0,3)}')
    await remove.click()
    instruction = await text.input_value()
    assert 'タイヤ' in instruction and '背景' in instruction and '浮き輪' not in instruction
    await remove.click()
    assert await text.input_value() == instruction and not queues
    await button.click()
    before = panel.locator('[data-i18n=compareBefore]')
    adopt = panel.locator('[data-i18n=apply]')
    thumb = panel.locator('.ph3-result-thumbnail canvas')
    await expect(before).to_be_enabled(timeout=20000)
    job = store.jobs(project)[0]
    request = job['request']
    assert job['status'] == 'succeeded' and request['mode'] == 'selection' and request['prompt'] == instruction
    assert request['comparison_plates'] and len(queues) == 1
    initial = await canvas_image(thumb)
    original = np.array(store.image(request['comparison_asset']))
    selected = store.image(request['selection_asset']).getchannel('R')
    assert np.any(initial != original)
    stage = page.locator('.ph3-canvas')
    transform = await stage.evaluate('c=>c.style.transform')
    await before.focus()
    await page.keyboard.down('Space')
    await expect(before).to_have_attribute('aria-pressed', 'true')
    assert np.array_equal(await canvas_image(thumb), original)
    canvas_before = await canvas_image(stage)
    await page.keyboard.up('Space')
    assert np.array_equal(await canvas_image(thumb), initial)
    await panel.locator('.ph3-result-thumbnail').hover()
    await page.mouse.down()
    assert np.any(await canvas_image(stage) != canvas_before) and await stage.evaluate('c=>c.style.transform') == transform
    await page.mouse.up()
    assert len(await page.evaluate('ph3Harness.editor.snapshot().layers')) == 2
    await adopt.click()
    await expect(adopt).to_be_disabled()
    pixels, doc = await save(page, store, project)
    assert np.array_equal(pixels, initial)  # same layer order, including the translucent foreground
    await adjust(page, panel, 14, 75)
    adjusted, doc = await save(page, store, project)
    await expect(before).to_be_enabled()
    assert np.array_equal(await canvas_image(thumb), adjusted)
    assert len(doc['layers']) == 3 and np.any(adjusted != pixels)
    measure = outside_changes(original, adjusted, selected)
    assert measure['outside_rgba_changed'] == 0 and len(queues) == 1
    await page.screenshot(path=output / 'selection-panel.png')

    await text.fill('次の作業のための別の指示')
    await page.locator('.ph3-left button[data-i18n=clear]').click()
    await expect(button).to_have_accessible_name('画像全体を生成')
    await modes.select_option('selection')
    await expect(button).to_be_disabled()
    await panel.locator('[data-i18n=generateVariant]').click()
    await expect(panel.locator('.ph3-result-nav')).to_be_visible(timeout=20000)
    variant = store.jobs(project)[0]['request']
    assert variant['variant_of'] == job['id'] and variant['config']['seed'] != request['config']['seed']
    for key in ('canvas_revision', 'source_asset', 'crop_asset', 'selection_asset', 'mask_asset', 'region',
                'prompt', 'instruction', 'references', 'generation_size', 'comparison_asset', 'comparison_plates'):
        assert variant[key] == request[key], key
    assert {**variant['config'], 'seed': request['config']['seed']} == request['config']
    assert len(queues) == 2 and await text.input_value() == '次の作業のための別の指示'
    await expect(adopt).to_be_enabled()
    await panel.locator('[data-i18n=nextResult]').click()
    await expect(adopt).to_be_disabled()
    await expect(before).to_be_enabled()
    assert np.array_equal(await canvas_image(thumb), adjusted)
    await page.close()
    return {**measure, 'boundary_queue_posts': 0, 'changed_pixels_after_blend': int(np.any(adjusted != pixels, axis=2).sum()),
            'variants_queued': 1, 'saved_inputs_identical': True, 'foreground_and_preview_match': True}


async def new_flow(browser, url, store, queues, errors):
    project = fixture(store, blank=True)['id']
    page, panel = await open_editor(browser, url, project, errors, narrow=True)
    button = panel.locator('[data-i18n=generate]')
    await expect(button).to_have_accessible_name('Generate new image')
    await expect(panel.locator('[data-i18n=removeFill]')).to_be_hidden()
    start = len(queues)
    await button.click()
    await page.wait_for_function('ph3Harness.editor.snapshot().layers.length===1')
    await expect(button).to_have_accessible_name('Regenerate entire image')
    await expect(panel.locator('[data-i18n=apply]')).to_be_disabled()
    await expect(panel.locator('[data-i18n=compareBefore]')).to_be_enabled()
    job = store.jobs(project)[0]
    assert job['request']['comparison_asset'] and not job['request']['source_asset'] and '20' not in queues[-1]
    await button.click()
    await page.wait_for_function('ph3Harness.editor.snapshot().layers.length===2')
    assert store.jobs(project)[0]['request']['mode'] == 'full' and len(queues) == start + 2
    await expect(panel.locator('[data-i18n=apply]')).to_be_disabled()
    await page.close()
    return {'auto_apply': True, 'new_and_full_queue_posts': 2, 'duplicate_layers': 0}


async def lasso_flow(browser, url, store, queues, errors):
    project = fixture(store)['id']
    page, panel = await open_editor(browser, url, project, errors)
    await page.route('**/output/locations',lambda route:route.fulfill(json={'default':'output','locations':[]}))
    settings = page.locator('.ph3-top [data-i18n=settings]')
    await settings.click()
    dialog = page.locator('.ph3-modal')
    sub = dialog.locator('[data-i18n-label=outputSubfolder]')
    await dialog.locator('[data-i18n-label=autoSaveImages]').check()
    await sub.fill('D:/wrong')
    await dialog.locator('.ph3-modal-actions .primary').click()
    await expect(sub).to_be_focused()
    await expect(sub).to_have_attribute('aria-invalid', 'true')
    for key in ('unload_on_switch', 'unload_after_generation'):
        await expect(dialog.locator('[data-i18n-label='+key+']')).not_to_be_checked()
    await sub.fill('portraits/labels/')
    await dialog.locator('[data-i18n-label=autoSaveImages]').uncheck()
    await dialog.locator('.ph3-modal-actions .primary').click()
    await expect(dialog).to_have_count(0)
    left = page.locator('.ph3-left')
    colors = [await left.locator('[data-i18n='+key+']').evaluate('e=>getComputedStyle(e).backgroundColor')
              for key in ('addText', 'bubble')]
    assert colors[0] == colors[1]
    await left.locator('[data-i18n=clear]').click()
    await left.locator('[data-i18n=lasso]').click()
    box = await page.locator('.ph3-canvas').bounding_box()
    def point(x,y): return box['x']+box['width']*x, box['y']+box['height']*y
    await page.mouse.move(*point(.35,.40))
    await page.mouse.down()
    for x,y in ((.55,.38),(.60,.55),(.40,.65),(.35,.40)):
        await page.mouse.move(*point(x,y),steps=5)
    await page.mouse.up()
    action=panel.get_by_role('button',name='選択部分を生成')
    await expect(action).to_be_visible()
    await panel.get_by_role('textbox',name='原文').fill('名札に「秋田」と書く')
    endpoint='**/projects/*/prepare'
    await page.route(endpoint,lambda route:route.fulfill(status=400,json={'error':{'code':'INVALID_OUTPUT','message':'Invalid subfolder'}}))
    previous=len(queues)
    await action.click()
    await expect(panel.get_by_role('alert')).to_contain_text('サブフォルダー')
    assert len(queues)==previous
    await page.unroute(endpoint)
    await action.click()
    await expect(panel.locator('[data-i18n=apply]')).to_be_enabled(timeout=20000)
    request=store.jobs(project)[0]['request']
    assert len(queues)==previous+1 and request['mode']=='selection' and request['prompt']=='名札に「秋田」と書く'
    await page.close()
    return {'queue_posts':1,'lasso':True,'path_error_visible':True,'retry':True,'text_button_neutral':True}


async def run(output, replay):
    output.mkdir(exist_ok=True, parents=True)
    dev_server.NAMES.update(dev_server.generation.NATIVE_NODES)
    dev_server.MODELS.update(NATIVE_MODELS)
    queues, errors = [], []
    with tempfile.TemporaryDirectory() as tmp:
        store = storage.Store(Path(tmp))
        app = dev_server.make_app(Path(tmp), mock_generation=True, delay=.05)
        @web.middleware
        async def count(request, handler):
            if request.method == 'POST' and request.path == '/prompt':
                queues.append((await request.json())['prompt'])
            return await handler(request)
        app.middlewares.append(count)
        runner = web.AppRunner(app)
        await runner.setup()
        try:
            site = web.TCPSite(runner, '127.0.0.1', 0)
            await site.start()
            url = 'http://127.0.0.1:' + str(runner.addresses[0][1])
            async with async_playwright() as playwright:
                browser = await launch_browser(playwright)
                try:
                    report = {'selection': await selection_flow(browser, url, store, queues, errors, output),
                              'new_and_full': await new_flow(browser, url, store, queues, errors),
                              'lasso': await lasso_flow(browser, url, store, queues, errors)}
                    if replay:
                        report['saved_candidate'] = await saved_flow(browser, url, store, queues, errors, output, replay)
                finally:
                    await browser.close()
            assert not errors, errors
            report.update(browser_errors=errors, gpu_inference=False)
            (output / 'results.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
            print(json.dumps(report, ensure_ascii=True))
        finally:
            await runner.cleanup()


async def saved_flow(browser, url, store, queues, errors, output, job_file):
    # Read only the immutable input/candidate assets into the disposable test store.
    archived = json.loads(job_file.read_text(encoding='utf-8'))
    request, result = deepcopy(archived['request']), deepcopy(archived['results'][0])
    root = job_file.parent.parent
    assert request['mode'] == 'selection'
    project_file = root / 'projects' / (archived['project_id'] + '.json')
    original_mask = request.get('selection_asset') or json.loads(project_file.read_text(encoding='utf-8'))['document']['selection_asset']
    ids = [original_mask, request['source_asset'], request['mask_asset'], result['asset'], result.get('layer_asset'), result.get('raw_asset')]
    for key in set(filter(bool, ids)):
        raw = (root / 'assets' / (key + '.png')).read_bytes()
        assert sha256(raw).hexdigest() == key
        store._write(store._path('assets', key), raw)
    doc = schema.default_document(*request['canvas'])
    doc['layers'] = [image_layer(request['source_asset'], *request['canvas'])]
    doc['selection_asset'] = original_mask
    doc['settings'].update(auto_apply=False, locale_mode='ja', output_preferences_version=1)
    doc['prompt']['original'] = request['original_prompt']
    project = store.create(doc)['id']
    request['canvas_revision'] = doc['canvas_revision']
    saved = store.create_job(project, request)
    store.finish_job(saved['id'], results=[result])
    initial_queue = len(queues)
    page, panel = await open_editor(browser, url, project, errors)
    await panel.locator('[data-i18n=apply]').click()
    initial, _ = await save(page, store, project)
    await adjust(page, panel, 32, 75)
    final, doc = await save(page, store, project)
    original = np.array(store.image(request['source_asset']))
    selected = store.image(original_mask).getchannel('R')
    measure = outside_changes(original, final, selected)
    assert outside_changes(original, initial, selected)['outside_rgba_changed'] == 0
    assert measure['outside_rgba_changed'] == 0 and len(queues) == initial_queue
    changes = int(np.any(initial != final, axis=2).sum())
    assert changes > 0 and len(doc['layers']) == 2
    await page.screenshot(path=output / 'saved-candidate-panel.png')
    await page.close()
    return {**measure, 'changed_pixels_after_blend': changes, 'boundary_queue_posts': len(queues)-initial_queue,
            'feather_px': 32, 'color_percent': 75}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--replay-job', type=Path)
    args = parser.parse_args()
    asyncio.run(run(args.output, args.replay_job))
