import {drawLayer} from './render.mjs?v=30111fb71c864e82';

// The thumbnail and the editor's existing pan/zoom view use the same frozen images.
export function candidatePreview({thumbnail, beforeButton, cache, onHold, onError, signal}) {
  const canvas = document.createElement('canvas');
  thumbnail.append(canvas);
  let key = null, scene = null, held = null, busy = false;

  function paint(context, before) {
    const {width, height, x, y, sourceWidth, sourceHeight, original, base, overlay, layer, rasters} = scene;
    context.clearRect(0, 0, width, height);
    const background = before ? original : base;
    if (background) context.drawImage(background, x, y, sourceWidth, sourceHeight);
    if (!before) {
      drawLayer(context, layer, rasters);
      if (overlay) context.drawImage(overlay, x, y, sourceWidth, sourceHeight);
    }
  }
  function drawThumbnail() {
    if (!scene) return;
    const ctx = canvas.getContext('2d');
    ctx.setTransform(canvas.width / scene.width, 0, 0, canvas.height / scene.height, 0, 0);
    paint(ctx, held === beforeButton);
  }
  function release() {
    if (!held) return;
    held.setAttribute('aria-pressed', 'false');
    held = null;
    onHold(null);
    drawThumbnail();
  }
  for (const control of [thumbnail, beforeButton]) {
    control.setAttribute('aria-pressed', 'false');
    const hold = () => {
      if (!scene || control.disabled) return;
      release();
      held = control;
      control.setAttribute('aria-pressed', 'true');
      drawThumbnail();
      onHold({width: scene.width, height: scene.height, draw: ctx => paint(ctx, control === beforeButton)});
    };
    control.onpointerdown = event => {
      if (event.button !== 0 || !event.isPrimary) return;
      control.setPointerCapture(event.pointerId);
      hold();
    };
    control.onpointerup = control.onpointercancel = control.onlostpointercapture = control.onblur = () => {
      if (held === control) release();
    };
    control.onkeydown = event => {
      if (![' ', 'Enter'].includes(event.key)) return;
      event.preventDefault();
      if (!event.repeat) hold();
    };
    control.onkeyup = event => {
      if ([' ', 'Enter'].includes(event.key)) { event.preventDefault(); release(); }
    };
  }
  window.addEventListener('blur', release, {signal});
  signal.addEventListener('abort', () => { release(); key = scene = null; }, {once: true});

  return async function update(nextKey, request, getLayer, isBusy) {
    busy = !!isBusy;
    const enable = () => {
      thumbnail.disabled = !!busy || !scene;
      beforeButton.disabled = !!busy || !scene?.original;
    };
    if (nextKey === key) { enable(); return; }
    release();
    key = nextKey;
    scene = null;
    canvas.width = canvas.height = 1;
    enable();
    if (!request) return;
    const originalKey = request.comparison_asset || request.source_asset;
    const plates = request.comparison_plates;
    try {
      const layer = getLayer();
      const [original, base, overlay, rasters] = await Promise.all([
        cache.get(originalKey), cache.get(plates?.base || originalKey), cache.get(plates?.overlay),
        cache.prepare({layers: [layer]})
      ]);
      if (key !== nextKey || signal.aborted) return;
      const [sourceWidth, sourceHeight] = request.canvas;
      const pad = request.padding;
      const width = pad ? layer.w : sourceWidth, height = pad ? layer.h : sourceHeight;
      scene = {width, height, x:pad?.left||0, y:pad?.top||0, sourceWidth, sourceHeight, original, base, overlay, layer, rasters};
      const scale = Math.min(1, 500 / Math.max(width, height));
      canvas.width = Math.max(1, Math.round(width * scale));
      canvas.height = Math.max(1, Math.round(height * scale));
      drawThumbnail();
      enable();
    } catch (error) {
      if (key === nextKey && !signal.aborted) onError(error);
    }
  };
}
