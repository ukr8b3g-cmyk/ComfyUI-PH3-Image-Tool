// The caller owns the once-per-dialog prompt; no download without a positive answer.
export async function ensureCutoutModel({client,catalog,method='isnet',confirmDownload,onStatus,tr}){
 const flag=method==='inspyrenet'?'inspyrenet_available':'model_available';
 if(catalog.cutout?.[flag])return true;
 if(!catalog.cutout?.onnx_available)return false;
 if(!await confirmDownload(tr(method+'DownloadConfirm')))return false;
 onStatus(tr(method+'Downloading'));
 let result;
 const body=method==='isnet'?{confirmed:true}:{confirmed:true,method};
 try{result=await client.post('/cutout/model/download',body);}
 catch(error){if(/404|not found/i.test(error.message))throw Error(tr('isnetRestart'));throw error;}
 if(!result.model_available)throw Error(tr(method+'DownloadFailed'));
 catalog.cutout[flag]=true;onStatus(tr(method+'DownloadReady'));return true;
}
