// The caller owns the once-per-dialog prompt; no download without a positive answer.
export async function ensureCutoutModel({client,catalog,method='isnet',confirmDownload,onStatus,tr}){
 const flag=method==='inspyrenet'?'inspyrenet_available':'model_available';
 const state=catalog.cutout;
 if(!state || (!state.onnx_available && !state.runtime_setup_on_confirmation))return false;
 const needsRuntime=!state.onnx_available,needsModel=!state[flag];
 if(!needsModel && !needsRuntime)return true;
 const steps=[];
 if(needsRuntime)steps.push(tr('cutoutRuntimeConfirm'));
 if(needsModel)steps.push(tr(method+'DownloadConfirm'));
 if(!await confirmDownload(steps.join('\n\n'),needsRuntime))return false;
 if(needsRuntime){
  onStatus(tr('cutoutRuntimeInstalling'));
  const runtime=await client.post('/cutout/runtime/setup',{confirmed:true});
  if(!runtime.onnx_available)throw Error(tr('cutoutRuntimeFailed'));
  state.onnx_available=true;
 }
 if(!needsModel)return true;
 onStatus(tr(method+'Downloading'));
 let result;
 const body=method==='isnet'?{confirmed:true}:{confirmed:true,method};
 try{result=await client.post('/cutout/model/download',body);}
 catch(error){if(/404|not found/i.test(error.message))throw Error(tr('isnetRestart'));throw error;}
 if(!result.model_available)throw Error(tr(method+'DownloadFailed'));
 catalog.cutout[flag]=true;onStatus(tr(method+'DownloadReady'));return true;
}
