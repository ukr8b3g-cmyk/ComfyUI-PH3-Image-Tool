import {MAX_PIXELS} from './core.mjs?v=3599d571002020b5';
import {HANDLES} from './viewport.mjs?v=01bc95baa1764cb1';

// Keep the mapping fixed while dragging, so a moving frame stays under the pointer.
export function outpaintFrame(stage, artwork, onPadding, closeSignal, onCommit) {
  const {width, height} = artwork;
  const frame = document.createElement('div');
  frame.className = 'ph3-outpaint-frame';
  stage.append(frame, artwork);
  for (const [id] of HANDLES) {
    const handle = document.createElement('span');
    handle.dataset.handle = id;
    frame.append(handle);
  }
  let padding = {left:0, right:0, top:0, bottom:0}, drag = null;
  let scale = 0, originX = 0, originY = 0;

  function layout(refit=false, fitBounds=false) {
    const w = width + padding.left + padding.right, h = height + padding.top + padding.bottom;
    const sw = stage.clientWidth, sh = stage.clientHeight;
    if (!sw || !sh) return;
    if (!drag && (refit || !scale || fitBounds && (originX-padding.left*scale<14 || originY-padding.top*scale<14 ||
        originX+(width+padding.right)*scale>sw-14 || originY+(height+padding.bottom)*scale>sh-14))) {
      scale = Math.min(sw*.72/w, sh*.72/h);
      originX = (sw-w*scale)/2+padding.left*scale;
      originY = (sh-h*scale)/2+padding.top*scale;
    }
    Object.assign(artwork.style, {left:originX+'px', top:originY+'px', width:width*scale+'px', height:height*scale+'px'});
    Object.assign(frame.style, {left:(originX-padding.left*scale)+'px', top:(originY-padding.top*scale)+'px',
      width:w*scale+'px', height:h*scale+'px'});
  }

  stage.onpointerdown = event => {
    const direction = HANDLES.find(([id])=>id===event.target.dataset.handle);
    if (drag || !event.isPrimary || ![0,1].includes(event.button) || !scale) return;
    event.preventDefault();
    stage.setPointerCapture(event.pointerId);
    stage.focus({preventScroll:true});
    if (!direction || event.button===1) {
      stage.style.cursor='grabbing';
      drag={id:event.pointerId, x:event.clientX, y:event.clientY, originX, originY};
      return;
    }
    stage.style.cursor = getComputedStyle(event.target).cursor;
    drag = {id:event.pointerId, x:event.clientX, y:event.clientY, padding, direction, scale};
  };
  function move(event) {
    if (!drag || event.pointerId!==drag.id) return;
    if (!drag.direction) {
      const w=(width+padding.right)*scale, h=(height+padding.bottom)*scale;
      originX=Math.max(20-w,Math.min(stage.clientWidth-20+padding.left*scale,drag.originX+event.clientX-drag.x));
      originY=Math.max(20-h,Math.min(stage.clientHeight-20+padding.top*scale,drag.originY+event.clientY-drag.y));
      layout();
      return;
    }
    const [,hx,hy] = drag.direction;
    const p = {...drag.padding}, xSide = hx<0?'left':'right', ySide = hy<0?'top':'bottom';
    const fixedW = width+p.left+p.right-(hx?p[xSide]:0);
    const fixedH = height+p.top+p.bottom-(hy?p[ySide]:0);
    // A corner can change both axes. Keep the opposite sides and the original image fixed.
    if (hy) {
      const limit = Math.min(8192, Math.floor(MAX_PIXELS/fixedW))-fixedH;
      p[ySide] = Math.max(0, Math.min(limit, drag.padding[ySide]+Math.round(hy*(event.clientY-drag.y)/drag.scale)));
    }
    if (hx) {
      const limit = Math.min(8192, Math.floor(MAX_PIXELS/(height+p.top+p.bottom)))-fixedW;
      p[xSide] = Math.max(0, Math.min(limit, drag.padding[xSide]+Math.round(hx*(event.clientX-drag.x)/drag.scale)));
    }
    onPadding(p);
  }
  stage.onpointermove = move;
  function end(event) {
    if (!drag || event.pointerId!==drag.id) return;
    if (event.type==='pointerup') move(event);
    else if (drag.direction) onPadding(drag.padding);
    else {originX=drag.originX;originY=drag.originY;}
    const resized=!!drag.direction;
    if(resized && event.type==='pointerup')onCommit();
    drag = null;
    stage.style.cursor = '';
    if (stage.hasPointerCapture(event.pointerId)) stage.releasePointerCapture(event.pointerId);
    layout(false,resized);
  }
  stage.onpointerup = stage.onpointercancel = stage.onlostpointercapture = end;
  const observer = new ResizeObserver(()=>layout(true));
  observer.observe(stage);
  closeSignal.addEventListener('ph3-close',()=>observer.disconnect(),{once:true});
  layout(true);
  return next => {
    const changed=Object.keys(next).some(side=>padding[side]!==next[side]);
    padding=next;layout(false,changed);
  };
}
