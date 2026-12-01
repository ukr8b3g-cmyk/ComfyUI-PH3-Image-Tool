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
from zipfile import ZipFile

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
    saved_doc = await page.evaluate('ph3Harness.editor.snapshot()')
    for scope in ('full', 'auto'):
        await modes.select_option(scope)
        await expect(adopt).to_have_accessible_name('レイヤーに採用')
    assert saved_doc == await page.evaluate('ph3Harness.editor.snapshot()')
    await expect(page.locator('.ph3-top [data-i18n=save]')).not_to_contain_text('*')
    await expect(panel.locator('.primary:visible')).to_have_count(1)
    assert await adopt.evaluate("e=>e.classList.contains('primary')")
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
    await expect(adopt).to_have_accessible_name('現在の画面へ手動取り込み')
    await panel.locator('[data-i18n=nextResult]').click()
    await expect(adopt).to_be_disabled()
    await expect(before).to_be_enabled()
    assert np.array_equal(await canvas_image(thumb), adjusted)
    await page.close()
    return {**measure, 'boundary_queue_posts': 0, 'changed_pixels_after_blend': int(np.any(adjusted != pixels, axis=2).sum()),
            'variants_queued': 1, 'saved_inputs_identical': True, 'foreground_and_preview_match': True}


async def outpaint_flow(browser, url, store, queues, errors, native):
    record = fixture(store)
    project, doc = record['id'], record['document']
    doc['settings']['model_engine'] = 'minimax_h3_image' if native else 'ph3'
    if not native:
        catalog = dev_server.MODELS
        for field, category in [('unet_name','diffusion_models'), ('clip_name','text_encoders'),
                                ('vae_name','vae'), ('lora_name','loras')]:
            doc['settings'][field] = catalog[category][0]
    doc['layers'][0]['x'] = 13
    doc['layers'][0]['opacity'] = .72
    doc['layers'][0]['locked'] = True
    doc['transparent'] = native
    doc['settings']['auto_apply'] = True  # outpainting always requires explicit confirmation
    doc['background_pattern'] = dict(type='linear-gradient', color='#602070', angle=17)
    store.save(project, doc, record['revision'])
    page, panel = await open_editor(browser, url, project, errors)
    before, original = await save(page, store, project)
    queue_count = len(queues)
    await panel.locator('[data-i18n=outpaint]').click()
    dialog = page.get_by_role('dialog', name='キャンバスを広げて生成')
    frame = dialog.locator('.ph3-outpaint-frame')
    artwork = dialog.locator('.ph3-outpaint-stage canvas')
    run = dialog.locator('[data-i18n=outpaintRun]')
    fields = {side: dialog.locator(f'[data-i18n-label=outpaint{side}]')
              for side in ('Left', 'Right', 'Top', 'Bottom')}

    async def drag(handle, dx, dy):
        scale = (await artwork.bounding_box())['width'] / doc['width']
        box = await frame.locator(f'[data-handle={handle}]').bounding_box()
        x, y = box['x'] + box['width'] / 2, box['y'] + box['height'] / 2
        await page.mouse.move(x, y)
        await page.mouse.down()
        await page.mouse.move(x + dx * scale, y + dy * scale, steps=5)
        await page.mouse.up()

    await expect(artwork).to_be_visible()
    await expect(run).to_be_disabled()
    await drag('nw', 5, 5)
    await expect(run).to_be_disabled()
    await drag('se', 8, 6)
    await expect(fields['Right']).to_have_value('8')
    await expect(fields['Bottom']).to_have_value('6')
    await page.keyboard.press('Escape')
    await expect(dialog).to_have_count(0)
    assert len(queues) == queue_count and await page.evaluate('ph3Harness.editor.snapshot().width') == 160
    await panel.locator('[data-i18n=outpaint]').click()
    await expect(artwork).to_be_visible()
    await expect(run).to_be_disabled()
    await fields['Top'].fill('8')
    await run.click()
    await expect(dialog.locator('[data-i18n=outpaintConfirm]')).to_be_enabled(timeout=20000)
    await dialog.locator('.ph3-modal-header [data-ph3-close]').click()
    await expect(dialog).to_have_count(0)
    await page.reload()
    await page.wait_for_function('!!window.ph3Harness')
    await expect(panel.locator('.ph3-result-panel')).to_be_hidden()
    assert not store.jobs(project)[0].get('outpaint_accepted')
    assert len(queues)==queue_count+1
    await panel.locator('[data-i18n=outpaint]').click()
    await expect(artwork).to_be_visible()
    await drag('nw', -19, -11)
    await page.keyboard.press('Control+z')
    await expect(fields['Left']).to_have_value('0')
    await expect(fields['Top']).to_have_value('0')
    await page.keyboard.press('Control+Shift+z')
    await expect(fields['Left']).to_have_value('19')
    await dialog.get_by_title('Ctrl+Z', exact=True).click()
    await page.keyboard.press('Control+y')
    await expect(fields['Top']).to_have_value('11')
    initial_box = await artwork.bounding_box()
    cx = initial_box['x'] + initial_box['width']/2
    cy = initial_box['y'] + initial_box['height']/2
    await page.mouse.move(cx,cy)
    await page.mouse.down()
    await page.mouse.move(cx+21,cy-13,steps=4)
    await page.mouse.up()
    moved = await artwork.bounding_box()
    assert abs(moved['x']-initial_box['x']-21)<1 and abs(moved['y']-initial_box['y']+13)<1
    await expect(fields['Left']).to_have_value('19')
    await drag('s', 0, 23)
    await fields['Right'].fill('8192')
    await expect(run).to_be_disabled()
    await fields['Right'].fill('5')
    right = await frame.bounding_box()
    src = await artwork.bounding_box()
    scale = src['width'] / doc['width']
    assert abs((right['x'] + right['width'] - src['x'] - src['width']) / scale - 5) < 0.1
    await drag('e', 2, 0)
    for side, amount in zip(fields, (19, 7, 11, 23), strict=True):
        await expect(fields[side]).to_have_value(str(amount))
    await expect(dialog.locator('output')).to_contain_text('186 × 154 px')
    assert len(queues) == queue_count+1
    confirm = dialog.locator('[data-i18n=outpaintConfirm]')
    await expect(confirm).to_be_disabled()
    await run.click()
    await expect(dialog).to_be_visible()
    await expect(confirm).to_be_enabled(timeout=20000)
    preview = dialog.locator('canvas.ph3-outpaint-result')
    await expect(preview).to_be_visible()
    normal = await dialog.bounding_box()
    pixels_before_resize = await canvas_image(preview)
    await dialog.get_by_role('button', name='最大化', exact=True).click()
    large = await dialog.bounding_box()
    assert large['width'] > normal['width'] and large['height'] > normal['height']
    await expect(fields['Top']).to_have_value('11')
    await expect(confirm).to_be_enabled()
    assert np.array_equal(await canvas_image(preview), pixels_before_resize)
    await dialog.locator('.ph3-modal-header h2').dblclick()
    await expect(dialog.get_by_role('button', name='最大化', exact=True)).to_be_visible()
    assert await dialog.bounding_box() == normal
    await fields['Right'].fill('9')
    await expect(confirm).to_be_disabled()
    await expect(preview).to_be_hidden()
    await fields['Right'].fill('7')
    await expect(preview).to_be_visible()
    await expect(confirm).to_be_enabled()
    await dialog.locator('textarea').fill('other scene')
    await expect(confirm).to_be_disabled()
    await dialog.locator('textarea').fill('')
    before_button = panel.locator('[data-i18n=compareBefore]')
    await expect(panel.locator('.ph3-result-panel')).to_be_hidden()
    assert await page.evaluate('ph3Harness.editor.snapshot().width') == 160
    job = store.jobs(project)[0]
    assert job['status'] == 'succeeded' and job['request']['mode'] == 'outpaint'
    graph = queues[-1]
    assert sum(n['class_type']=='LoraLoaderModelOnly' for n in graph.values()) == (0 if native else 1)
    assert graph['6']['class_type'] == ('MiniMaxH3ImageConditioning' if native else 'PH3ImageConditioning')
    assert ('45' in graph) == native
    adopt = panel.locator('[data-i18n=apply]')
    inline_pixels = await canvas_image(preview)
    assert await page.evaluate('ph3Harness.editor.snapshot().layers.length') == len(original['layers'])
    await confirm.click()
    await expect(dialog).to_have_count(0)
    await expect(adopt).to_be_disabled()
    await expect(before_button).to_be_enabled(timeout=20000)
    thumbnail = await canvas_image(panel.locator('.ph3-result-thumbnail canvas'))
    after, expanded = await save(page, store, project)
    assert (expanded['width'], expanded['height']) == (186,154)
    assert np.array_equal(after[11:131,19:179], before)
    assert np.array_equal(thumbnail, after) and np.array_equal(inline_pixels, after)
    assert len(expanded['layers']) == len(original['layers'])+1
    for previous, current in zip(original['layers'],expanded['layers']):
        assert current == {**previous,'x':previous['x']+19,'y':previous['y']+11}
    old_mask = np.array(store.image(original['selection_asset']))[:,:,0]
    new_mask = np.array(store.image(expanded['selection_asset']))[:,:,0]
    assert np.array_equal(new_mask[11:131,19:179],old_mask) and new_mask.sum()==old_mask.sum()
    extension=np.array(store.image(expanded['layers'][-1]['asset']))
    outside=np.ones(extension.shape[:2],dtype=bool)
    outside[11:131,19:179]=False
    assert not extension[~outside].any() and np.all(extension[outside,3]==255)
    await page.locator('.ph3-top [data-i18n=undo]').click()
    reverted, undo_doc = await save(page,store,project)
    assert np.array_equal(reverted,before) and undo_doc['layers']==original['layers']
    await page.locator('.ph3-top [data-i18n=redo]').click()
    redone, _ = await save(page,store,project)
    assert np.array_equal(redone,after)
    await page.reload()
    await page.wait_for_function('!!window.ph3Harness')
    reopened, saved = await save(page,store,project)
    assert np.array_equal(reopened,after) and saved['layers']==expanded['layers']
    assert len(queues) == queue_count+2
    await page.close()
    return dict(original_pixels=before.shape[0]*before.shape[1], original_rgba_changes=0,
                extension_pixels=int(outside.sum()), drag_and_numeric_sync=True, cancel_queue_posts=0,
                closed_preview_hidden_after_reload=True, queued=2, undo_redo_reload=True)


async def new_flow(browser, url, store, queues, errors):
    project = fixture(store, blank=True)['id']
    page, panel = await open_editor(browser, url, project, errors, narrow=True)
    button = panel.locator('[data-i18n=generate]')
    await expect(button).to_have_accessible_name('Generate new image')
    assert await button.evaluate("e=>e.classList.contains('primary')")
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
    adopted = panel.locator('[data-i18n=apply]')
    await expect(adopted).to_be_disabled()
    await expect(adopted).to_have_accessible_name('Applied')
    top = page.locator('.ph3-top')
    more = top.get_by_role('button', name='More actions')
    direct = top.locator('[data-i18n=portable]')
    await expect(direct).to_be_visible()
    await expect(more).to_be_hidden()
    for width in (850, 800):
        await page.set_viewport_size(dict(width=width, height=800))
        await expect(direct).to_be_hidden()
        await more.focus()
        await page.keyboard.press('Enter')
        dialog = page.get_by_role('dialog', name='More actions')
        export = dialog.get_by_role('button', name='Export project')
        await expect(export).to_be_visible()
        if width == 850:
            await page.keyboard.press('Escape')
            await expect(more).to_be_focused()
        else:
            async with page.expect_download() as downloaded:
                await export.click()
            archive = await downloaded.value
            assert archive.suggested_filename.endswith('.ph3tool')
            with ZipFile(await archive.path()) as files:
                assert files.testzip() is None
                assert json.loads(files.read('project.json')) == store.read(project)['document']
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
    await expect(dialog.locator('.ph3-modal-actions [role=status]')).to_contain_text('設定を適用しました')
    await dialog.locator('[data-ph3-close]').click()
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
    dev_server.NAMES.update(dev_server.generation.OUTPAINT_MASK_NODES)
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
                    for native, name in [(True,'minimax'),(False,'ph3')]:
                        report['outpaint_'+name] = await outpaint_flow(browser,url,store,queues,errors,native)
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
