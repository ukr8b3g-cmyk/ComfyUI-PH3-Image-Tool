import test from 'node:test';import assert from 'node:assert/strict';
import {ensureCutoutModel} from '../web/cutout-model.mjs';
const ready=()=>({cutout:{onnx_available:true,model_available:false}});
test('setup, model download and retry share explicit consent',async()=>{
 const catalog={cutout:{runtime_setup_on_confirmation:true,onnx_available:false,inspyrenet_available:false}};
 const requests=[],prompts=[];let fail=true;
 const opts={catalog,method:'inspyrenet',onStatus(){},tr:k=>k,confirmDownload:text=>{prompts.push(text);return true;},
  client:{post:async(path,body)=>{assert.equal(body.confirmed,true);requests.push(path);
   if(path.endsWith('/setup'))return {onnx_available:true};
   if(fail)throw Error('download failed');return {model_available:true};}}};
 await assert.rejects(ensureCutoutModel(opts),/download failed/);fail=false;
 assert(await ensureCutoutModel(opts));assert(await ensureCutoutModel(opts));
 assert.deepEqual(prompts,['cutoutRuntimeConfirm\n\ninspyrenetDownloadConfirm','inspyrenetDownloadConfirm']);
 assert.deepEqual(requests,['/cutout/runtime/setup','/cutout/model/download','/cutout/model/download']);
});
test('model already present requires runtime consent only',async()=>{
 const catalog={cutout:{runtime_setup_on_confirmation:true,onnx_available:false,inspyrenet_available:true}};
 const requests=[];let consent=false;
 const opts={catalog,method:'inspyrenet',onStatus(){},tr:k=>k,confirmDownload:text=>{assert.equal(text,'cutoutRuntimeConfirm');return consent;},
  client:{post:async path=>{requests.push(path);return {onnx_available:true};}}};
 assert.equal(await ensureCutoutModel(opts),false);assert.deepEqual(requests,[]);
 consent=true;assert(await ensureCutoutModel(opts));assert.deepEqual(requests,['/cutout/runtime/setup']);
});
test('a confirmed InSPyReNet download marks only the selected model as available',async()=>{
 const catalog=ready(),requests=[];
 const options={catalog,method:'inspyrenet',tr:key=>key,onStatus(){},
  confirmDownload:key=>key==='inspyrenetDownloadConfirm',
  client:{post:async(path,body)=>{requests.push([path,body]);return {model_available:true};}}};
 assert.equal(await ensureCutoutModel(options),true);
 assert.equal(await ensureCutoutModel(options),true);
 assert.deepEqual(requests,[['/cutout/model/download',{confirmed:true,method:'inspyrenet'}]]);
 assert.equal(catalog.cutout.inspyrenet_available,true);
 assert.equal(catalog.cutout.model_available,false);
});
test('cancelled model prompt never starts a network download',async()=>{let requested=0;const catalog=ready();assert.equal(await ensureCutoutModel({catalog,client:{post(){requested++;}},confirmDownload:()=>false,onStatus(){},tr:k=>k}),false);assert.equal(requested,0);assert.equal(catalog.cutout.model_available,false);});
test('installed model and missing runtime do not prompt or download',async()=>{for(const cutout of [{onnx_available:true,model_available:true},{onnx_available:false,model_available:false}]){let calls=0;await ensureCutoutModel({catalog:{cutout},confirmDownload:()=>calls++,client:{post:()=>calls++}});assert.equal(calls,0);}});
test('positive consent starts one approved download and later calls reuse it',async()=>{const catalog=ready();let calls=0;const opts={catalog,client:{post:async(path,body)=>{calls++;assert.equal(path,'/cutout/model/download');assert.deepEqual(body,{confirmed:true});return{model_available:true};}},confirmDownload:()=>true,onStatus(){},tr:k=>k};assert.equal(await ensureCutoutModel(opts),true);assert.equal(await ensureCutoutModel(opts),true);assert.equal(calls,1);});
test('failed download does not mark the model as installed',async()=>{const catalog=ready();await assert.rejects(ensureCutoutModel({catalog,client:{post:async()=>{throw Error('network failed');}},confirmDownload:()=>true,onStatus(){},tr:k=>k}),/network failed/);assert.equal(catalog.cutout.model_available,false);});
