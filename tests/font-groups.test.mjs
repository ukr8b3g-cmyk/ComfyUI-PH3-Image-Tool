import test from 'node:test';import assert from 'node:assert/strict';import {groupFonts} from '../web/source-fonts.mjs';
const fonts=[{id:'bold1',family:'Yu Gothic',style:'Bold'},{id:'reg',family:'Yu Gothic',style:'Regular',primary_style:true},{id:'bold2',family:'Yu Gothic',style:'Bold'},{id:'light',family:'Yu Gothic',style:'Light'},{id:'other',family:'Meiryo',style:'Regular',primary_style:true}];
test('font families collapse duplicate styles and prefer regular',()=>{const g=groupFonts(fonts);assert.equal(g.length,2);assert.equal(g[0].variants.length,3);assert.equal(g[0].fonts.length,4);assert.equal(g[0].primary.id,'reg');assert.deepEqual(fonts.map(f=>f.id),['bold1','reg','bold2','light','other']);});
test('existing saved duplicate ID remains the selectable representative',()=>{const g=groupFonts(fonts,'bold2')[0];assert.equal(g.primary.id,'bold2');assert.equal(g.variants.find(f=>f.style==='Bold').id,'bold2');assert.equal(g.variants.length,3);});
test('family/style normalization and empty catalog',()=>{assert.equal(groupFonts([{id:'a',family:' A  Font ',style:'BOLD'},{id:'b',family:'a font',style:'bold'}])[0].variants.length,1);assert.deepEqual(groupFonts([]),[]);});

test('font requests use the ComfyUI base once and still work standalone', async t => {
  const urls = [];
  const previous = ['comfyAPI', 'FontFace', 'document'].map(key => [key, Object.getOwnPropertyDescriptor(globalThis, key)]);
  t.after(() => {
    for (const [key, descriptor] of previous) {
      if (descriptor) Object.defineProperty(globalThis, key, descriptor);
      else delete globalThis[key];
    }
  });
  globalThis.FontFace = class { constructor(_, src) { urls.push(src); } async load() {return this;} };
  globalThis.document = {fonts: {add() {}}};
  const {loadFont} = await import('../web/source-fonts.mjs');
  globalThis.comfyAPI = {app: {app: {api: {apiURL: path => '/base/api' + path}}}};
  await loadFont({id:'font A'});
  delete globalThis.comfyAPI;
  await loadFont({id:'font B'});
  assert.deepEqual(urls, ['url("/base/api/ph3_image_tool/fonts/font%20A")', 'url("/ph3_image_tool/fonts/font%20B")']);
});
