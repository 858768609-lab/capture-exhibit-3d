(() => {
'use strict';
const {T,GLTFLoader,OrbitControls,RoomEnvironment,gunzipSync,MeshBVH,acceleratedRaycast,CENTER,createTrace}=window.ExhibitEngine;
const $=id=>document.getElementById(id);
const host=window.ExhibitTraceHost;
let active=host?null:JSON.parse($('catalog').textContent);
let hostEntry=null, textureMode='native';
const canvas=$('stageCanvas'),stage=$('stage'),still=$('still'),status=$('status');
const embeddedInHall=window.parent!==window&&(window.ExhibitTraceHost||location.hash==='#hall-embed');
if(embeddedInHall){
 document.body.dataset.hallEmbed='true';
 document.addEventListener('keydown',event=>{
  if(event.key!=='Escape'||event.defaultPrevented||event.isComposing)return;
  event.preventDefault();
  window.parent.postMessage({type:'leimu:close-exhibit'},'*');
 });
}
let fitPoints=[],object,renderer,scene,camera,orbit,box,radius=1,baseDistance=1,userMoved=false;
const controls=[$("minus"),$("plus"),$("reset")];
function announce(message){status.hidden=!message;status.textContent=message}
let tracer=null, traceJob=0, frameHandle=0, traceOn=false, traceWasRaw=false, traceRequest;
let cameraEpoch=0, presentedEpoch=-1, traceFrame=0, lastChange=0, refining=false, lastStillSample=0;
const lastViewProjection=new T.Matrix4(), viewProjection=new T.Matrix4();
let lastBufferWidth=0, lastBufferHeight=0;
const original=new WeakMap(), rawMaterials=new Map();
let rawMode=false, inspected=null;
let orbitCenter=null,interacting=false,lastHitTime=0;
let macroDistance=0,keyboardOrbit=false,previousHeading=new T.Vector3();
const exhibitViews=mountExhibitViewpoints({
 T,stage,canvas,render:repaint,
 read:()=>object&&camera&&orbit&&box?{camera,orbit,box,radius,fitPoints,front:active.front}:null,
 onMove:()=>{macroDistance=0;userMoved=true}
});
function unlit(source) {
 if(rawMaterials.has(source))return rawMaterials.get(source);
 const tex=source.map?.clone();
 if(tex){tex.magFilter=T.LinearFilter;tex.minFilter=T.LinearMipMapLinearFilter;tex.needsUpdate=true}
 const m=new T.MeshBasicMaterial({map:tex,color:source.color?.clone()||0xffffff,side:source.side,toneMapped:false,vertexColors:source.vertexColors});
 rawMaterials.set(source,m);return m;
}
function applyRaw(on){
 rawMode=on;inspected=null;document.body.dataset.raw=String(on);$('texel').hidden=true;
 if(orbit)orbit.enableZoom=!on;
 if(object)object.traverse(o=>{if(!o.isMesh)return;if(!original.has(o))original.set(o,o.material);const source=original.get(o);
 o.material=on?(Array.isArray(source)?source.map(unlit):unlit(source)):source;});
 if(!on){for(const [base,m] of rawMaterials){if(m.map&&m.map===base.map){m.map.magFilter=T.LinearFilter;m.map.needsUpdate=true}else m.map?.dispose();m.dispose()}rawMaterials.clear()}
}
function projectedRatio(hit){
 if(!hit?.face||!hit.object.geometry.attributes.uv)return 0;
 const obj=hit.object,base=original.get(obj)||obj.material,mat=Array.isArray(base)?base[hit.face.materialIndex]:base;
 const image=mat.map?.image;if(!image?.width)return 0;
 const geo=obj.geometry,uvLayer=geo.attributes[mat.map.channel?'uv'+mat.map.channel:'uv']||geo.attributes.uv,ids=[hit.face.a,hit.face.b,hit.face.c],ww=canvas.clientWidth*(devicePixelRatio||1),hh=canvas.clientHeight*(devicePixelRatio||1);
 const vertices=ids.map(i=>new T.Vector3().fromBufferAttribute(geo.attributes.position,i).applyMatrix4(obj.matrixWorld));
 const P=vertices.map(v=>{const pt=v.clone().project(camera);return new T.Vector2(pt.x*ww*.5,pt.y*hh*.5)});
 const U=ids.map(i=>{const pt=new T.Vector2().fromBufferAttribute(uvLayer,i);pt.applyMatrix3(mat.map.matrix);return pt.multiply(new T.Vector2(image.width,image.height))});
 const u=U[1].sub(U[0]),v=U[2].sub(U[0]),x=P[1].sub(P[0]),y=P[2].sub(P[0]);
 const ta=Math.abs(u.cross(v)),sa=Math.abs(x.cross(y));
 return ta>.000001&&sa>0?Math.sqrt(sa/ta):0;
}
function meter(){
 const ratio=rawMode&&inspected?projectedRatio(inspected):0;
 if(!Number.isFinite(ratio)||ratio<.01){$('texel').hidden=true;delete document.body.dataset.pixelRatio;return}
 $('texel').hidden=false;$('texel').textContent='1 个纹理像素 ≈ '+ratio.toFixed(2)+' 个屏幕像素';document.body.dataset.pixelRatio=ratio.toFixed(3);
}
function hitAt(x=0,y=0){
 const ray=new T.Raycaster();ray.firstHitOnly=true;ray.setFromCamera(new T.Vector2(x,y),camera);return ray.intersectObject(object,true)[0];
}
function centerOrbitOnRay(){
 if(!orbitCenter)return;
 const dir=orbit.target.clone().sub(camera.position).normalize();
 const depth=orbitCenter.clone().sub(camera.position).dot(dir);
 if(depth>0)orbit.target.copy(camera.position).addScaledVector(dir,depth);
}
function makeStudyShell(root,centre,radius){
  const step=15, radii=[], ray=new T.Raycaster();
  ray.firstHitOnly=true;
  const start=Math.max(.01,radius*2.2), axis=new T.Vector3(), eye=new T.Vector3();
  for(let e=-90;e<=90;e+=step){
    const band=[], lat=T.MathUtils.degToRad(e);
    for(let az=0;az<360;az+=step){
      const a=T.MathUtils.degToRad(az);axis.set(Math.cos(lat)*Math.cos(a),Math.sin(lat),Math.cos(lat)*Math.sin(a));
      eye.copy(centre).addScaledVector(axis,start);ray.set(eye,axis.clone().negate());
      const hit=ray.intersectObject(root,true)[0];
      band.push(hit?Math.max(0,Math.round((start-hit.distance)*1000)):0);
    }
    radii.push(band);
  }
  return {step,radii};
}
function keepEyeOutside(){
 if(!orbitCenter||!active.orbitShell)return;
 const d=camera.position.clone().sub(orbitCenter),dist=d.length();if(dist<.0001)return;
 const {step,radii}=active.orbitShell,t=T.MathUtils.radToDeg,cols=radii[0].length;
 const x=((t(Math.atan2(d.z,d.x))+360)%360)/step,y=(t(Math.asin(T.MathUtils.clamp(d.y/dist,-1,1)))+90)/step;
 const xx=Math.floor(x),yy=Math.min(radii.length-1,Math.floor(y)),next=Math.min(yy+1,radii.length-1);
 const outer=Math.max(radii[yy][xx%cols],radii[yy][(xx+1)%cols],radii[next][xx%cols],radii[next][(xx+1)%cols])*.001+.008;
 if(dist<outer){camera.position.copy(orbitCenter).addScaledVector(d,outer/dist);camera.lookAt(orbit.target);camera.updateMatrixWorld(true)}
}
function rememberWorkingDistance(){
 macroDistance=0;if(!orbitCenter||!rawMode||!object)return;
 camera.updateMatrixWorld(true);const hit=hitAt();
 if(hit){macroDistance=hit.distance;previousHeading.copy(camera.position).sub(orbit.target).normalize()}
}
function keepWorkingDistance(){
 if(!macroDistance||!rawMode||!(interacting||keyboardOrbit))return;
 const heading=camera.position.clone().sub(orbit.target).normalize();
 if(heading.distanceToSquared(previousHeading)<1.e-8)return;
 previousHeading.copy(heading);
 const hits=[[0,0],[-.10,0],[.10,0],[0,-.10],[0,.10]]
   .map(([x,y])=>hitAt(x,y)?.point).filter(Boolean);
 if(hits.length<2)return;
 const distances=hits.map(point=>camera.position.clone().sub(point).dot(heading)).sort((a,b)=>a-b);
 const depth=distances[Math.floor(distances.length/2)],margin=macroDistance*.09;
 const difference=macroDistance-depth;
 if(Math.abs(difference)<=margin)return;
 // Keep the millimetres of wood covered by the chosen lens nearly constant as
 // a projecting lobe comes forward. A wheel zoom still changes the lens normally.
 const gap=camera.position.distanceTo(orbit.target);
 const move=T.MathUtils.clamp(difference-Math.sign(difference)*margin,radius*.36-gap,radius*5.5-gap);
 camera.position.addScaledVector(heading,move);camera.lookAt(orbit.target);camera.updateMatrixWorld(true);
}
function nativeFocus(hit){
 if(!hit)return;
 // Inspect a source pixel from the current eye. Moving the eye into a crevice would expose a different surface.
 orbit.target.copy(hit.point);orbit.update();camera.updateMatrixWorld(true);
 const ratio=projectedRatio(hit);if(!Number.isFinite(ratio)||ratio<=0)return;
 const halfAngle=T.MathUtils.degToRad(camera.fov)*.5;
 camera.fov=T.MathUtils.clamp(T.MathUtils.radToDeg(2*Math.atan(Math.tan(halfAngle)*ratio)),1,110);
 userMoved=true;inspected=hit;centerOrbitOnRay();camera.updateProjectionMatrix();rememberWorkingDistance();repaint();meter();
}
function stopTrace(restore=true){
 const wasTracing=traceOn;
 ++traceJob;cancelAnimationFrame(frameHandle);frameHandle=0;traceOn=false;
 traceRequest?.abort();traceRequest=null;
 tracer?.dispose();tracer=null;$('trace').setAttribute('aria-pressed','false');
 $('traceStatus').hidden=true;document.body.dataset.samples=document.body.dataset.traceSamples='0';
 if($('traceTextureMode'))$('traceTextureMode').hidden=true;
 document.body.dataset.traceMode='off';
 if(restore && wasTracing && object){applyRaw(traceWasRaw);if(rawMode)inspected=hitAt()}
}
function showStandardView(error) {
 stopTrace();
 renderer.setRenderTarget(null);
 repaint();
 console.warn('光追未能显示当前展品',error);
 announce('当前使用标准显示。');
}
function scheduleTrace(){
 if(traceOn && tracer && !frameHandle)frameHandle=requestAnimationFrame(drawSample);
}
function invalidateTraceCamera(force=false){
 camera.updateMatrixWorld(true);
 viewProjection.multiplyMatrices(camera.projectionMatrix,camera.matrixWorldInverse);
 if(!force && viewProjection.equals(lastViewProjection) && lastBufferWidth===canvas.width &&
    lastBufferHeight===canvas.height)return;
 lastViewProjection.copy(viewProjection);lastBufferWidth=canvas.width;lastBufferHeight=canvas.height;
 cameraEpoch++;lastChange=performance.now();
 document.body.dataset.traceCameraEpoch=String(cameraEpoch);
 scheduleTrace();
}
function drawSample(time){
 frameHandle=0;
 if(!tracer || !traceOn)return;
 const state=document.body.dataset;
 const moving=presentedEpoch!==cameraEpoch || time-lastChange<(interacting?240:140);
 try{
  if(moving){
   refining=false;
   if(tracer.renderMoving(camera)){
    presentedEpoch=cameraEpoch;state.traceMode='moving';state.traceFrame=String(++traceFrame);
    state.traceAccumEpoch=String(cameraEpoch);state.samples=state.traceSamples='1';
    state.traceWidth=String(tracer.width);state.traceHeight=String(tracer.height);
    $('traceStatus').textContent='实时光追 · 移动中';
   }
   scheduleTrace();
   return;
  }
  if(!refining){
   tracer.reset(camera);refining=true;lastStillSample=0;
   state.traceMode='settling';$('traceStatus').textContent='实时光追 · 细化中';
  }
  const n=Math.floor(tracer.render());
  state.samples=state.traceSamples=String(n);
  if(n>lastStillSample){
   lastStillSample=n;state.traceFrame=String(++traceFrame);state.traceAccumEpoch=String(cameraEpoch);
   state.traceWidth=String(tracer.width);state.traceHeight=String(tracer.height);
   state.traceMode=n>=8?'still':'settling';
   $('traceStatus').textContent='实时光追 · '+n+' 次采样';
  }
  if(n<128)scheduleTrace();
 }catch(e){showStandardView(e);}
}
async function startTrace(){
 if(!object)return;
 stopTrace();traceWasRaw=rawMode;if(rawMode)applyRaw(false);const my=traceJob;traceOn=true;
 traceRequest=new AbortController();const signal=traceRequest.signal;
 $('trace').setAttribute('aria-pressed','true');
 $('traceStatus').hidden=false;$('traceStatus').textContent='正在准备光追场景';announce('');
 await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
 if(!traceOn||my!==traceJob)return;
 const hdControl=$('traceTextureMode');
 const useHd=Boolean(hostEntry?.traceTextureMode);
 const portablePhotoAtlas=Boolean(hostEntry?.portablePhotoAtlas);
 try{const candidate=await createTrace(renderer,scene,camera,{signal,quality:matchMedia('(min-width:720px)').matches?'detail':'auto',textureMode:useHd?textureMode:undefined,portablePhotoAtlas,onProgress:({phase,textureSize,textureDimensions,hdEligible,nativeTexture})=>{if(my!==traceJob)return;document.body.dataset.traceTexture=String(textureSize||0);document.body.dataset.traceDimensions=textureDimensions?.join('×')||'';if(phase==='compiling')$('traceStatus').textContent=host?'正在准备展品光追材质':'正在编译光追着色器';if(hdControl){hdControl.hidden=!hdEligible;hdControl.setAttribute('aria-pressed',String(!!nativeTexture));hdControl.textContent=nativeTexture?'高清贴图已开':'高清贴图已关'}},onError:e=>{if(!signal.aborted)console.warn(e)}});
 if(candidate.compiled){
   try{
     await candidate.compiled();
   }catch(error){candidate.dispose();throw error}
 }
 if(my!==traceJob){candidate.dispose();return}
 tracer=candidate;presentedEpoch=-1;refining=false;invalidateTraceCamera(true);
 }catch(e){if(my===traceJob){
   const largeAtlas=hdControl?.getAttribute('aria-pressed')==='true'||portablePhotoAtlas;
   const retry=useHd&&textureMode==='native'&&largeAtlas&&!renderer.getContext().isContextLost();
   if(retry){textureMode='balanced';startTrace();return}
   showStandardView(e);
 }}
}
function repaint(){
 if(!renderer||!scene||!camera)return;
 if(orbitCenter){keepEyeOutside();camera.updateMatrixWorld(true);keepWorkingDistance();keepEyeOutside();camera.updateMatrixWorld(true);
  if(rawMode&&interacting&&performance.now()-lastHitTime>55){inspected=hitAt();lastHitTime=performance.now()}}
 if(traceOn&&tracer){invalidateTraceCamera();return}
 renderer.render(scene,camera);
 meter();

}

$('trace').onclick=()=>{if(traceOn){stopTrace();repaint();announce('')}else{startTrace()}};
if($('traceTextureMode'))$('traceTextureMode').onclick=()=>{
 textureMode=textureMode==='native'?'balanced':'native';
 if(traceOn)startTrace();
};
const sphericalUp=new T.Vector3(0,1,0);
function setViewUp(up){
 if(up)camera.up.fromArray(up).normalize();else camera.up.copy(sphericalUp);
 // This bundled OrbitControls caches the basis it uses for every drag and pinch.
 orbit._quat.setFromUnitVectors(camera.up,sphericalUp);
 orbit._quatInverse.copy(orbit._quat).invert();
}
function focusAt(clientX,clientY){
 if(!object)return;const bounds=canvas.getBoundingClientRect(),ray=new T.Raycaster();
 ray.setFromCamera(new T.Vector2((clientX-bounds.left)*2/bounds.width-1,1-(clientY-bounds.top)*2/bounds.height),camera);
 const hit=ray.intersectObject(object,true)[0];if(!hit)return;if(rawMode){nativeFocus(hit);return}
 const dir=camera.position.clone().sub(orbit.target).normalize();orbit.target.copy(hit.point);
 const dist=Math.max(radius*.065,Math.min(camera.position.distanceTo(hit.point)*.48,radius*.68));
 camera.position.copy(hit.point).addScaledVector(dir,dist);userMoved=true;orbit.update();repaint();
}
canvas.addEventListener('dblclick',e=>focusAt(e.clientX,e.clientY));
let touchTap=null;
canvas.addEventListener('pointerup',e=>{if(e.pointerType!=='touch')return;const t=performance.now();
 if(touchTap && t-touchTap.t<345 && Math.hypot(e.clientX-touchTap.x,e.clientY-touchTap.y)<22){focusAt(e.clientX,e.clientY);touchTap=null}
 else touchTap={t,x:e.clientX,y:e.clientY};
});
function unpack(data){const bytes=typeof Uint8Array.fromBase64==="function"?Uint8Array.fromBase64(data):(()=>{const str=atob(data),a=new Uint8Array(str.length);for(let i=0;i<a.length;i++)a[i]=str.charCodeAt(i);return a})();const b=gunzipSync(bytes);return b.buffer.slice(b.byteOffset,b.byteOffset+b.byteLength)}
function initGL(){
 renderer=new T.WebGLRenderer({canvas,antialias:true,alpha:true,powerPreference:"high-performance"});renderer.setPixelRatio(Math.min(devicePixelRatio||1,renderer.capabilities.maxTextureSize/Math.max(1,stage.clientWidth,stage.clientHeight)));
 renderer.setClearColor(0xf6f1e7,0);renderer.outputColorSpace=T.SRGBColorSpace;renderer.toneMapping=T.ACESFilmicToneMapping;renderer.toneMappingExposure=1.03;
 renderer.debug.onShaderError=(gl,program)=>{throw Error(gl.getProgramInfoLog(program)||'着色器链接失败')};
 scene=new T.Scene();const env=new RoomEnvironment(),pm=new T.PMREMGenerator(renderer);scene.environment=pm.fromScene(env,.04).texture;scene.environmentIntensity=.85;env.dispose();pm.dispose();
 const hemi=new T.HemisphereLight(0xfff9ee,0xbaa68b,.65),key=new T.DirectionalLight(0xfff8ec,1.25),fill=new T.DirectionalLight(0xf4f5ff,.46);key.position.set(-4,6,3);fill.position.set(4,.8,-3);scene.add(hemi,key,fill);
 camera=new T.PerspectiveCamera(36,1,.001,1000);orbit=new OrbitControls(camera,canvas);orbit.enablePan=true;orbit.screenSpacePanning=true;orbit.rotateSpeed=.72;orbit.zoomSpeed=.85;orbit.addEventListener("change",repaint);orbit.addEventListener("start",()=>{userMoved=true;interacting=true});
 orbit.addEventListener("end",()=>{interacting=false;if(rawMode&&object){inspected=hitAt();repaint()}});
 new ResizeObserver(resize).observe(stage);
}
function dimensions(){
 const w=Math.max(1,stage.clientWidth),h=Math.max(1,stage.clientHeight);
 camera.aspect=w/h;renderer.setSize(w,h,false);return [w,h];
}
function orbitDefault(){
 userMoved=false;
 macroDistance=0;
 orbit.enabled=true;const centre=box.getCenter(new T.Vector3()),dir=new T.Vector3(...(active.front||[.85,.57,1])).normalize();setViewUp(active.frontUp);const right=new T.Vector3().crossVectors(camera.up,dir).normalize(),up=new T.Vector3().crossVectors(dir,right);
 camera.fov=hostEntry&&active.frontTanHalfFov?T.MathUtils.radToDeg(2*Math.atan(active.frontTanHalfFov/camera.aspect)):(hostEntry?.frontFov??35);const tan=Math.tan(T.MathUtils.degToRad(camera.fov/2)),horizontal=tan*camera.aspect/1.18,vertical=tan/1.18;
 let lx=-Infinity,rx=Infinity,by=-Infinity,ty=Infinity;
 const samples=fitPoints.length?fitPoints:[box.min,box.max];
 for(const point of samples){
  const v=point.clone().sub(centre),z=v.dot(dir),x=v.dot(right),y=v.dot(up);
  lx=Math.max(lx,x+horizontal*z);rx=Math.min(rx,x-horizontal*z);by=Math.max(by,y+vertical*z);ty=Math.min(ty,y-vertical*z);
 }
 const dist=Math.max(radius,(lx-rx)/(2*horizontal),(by-ty)/(2*vertical));
 centre.addScaledVector(right,(lx+rx)/2).addScaledVector(up,(by+ty)/2);
 baseDistance=dist;orbit.minDistance=radius*.035;orbit.maxDistance=Math.max(radius*8,dist*4);
 camera.near=Math.max(radius*.0005,.0001);camera.far=Math.max(radius*50,dist*10);
 orbit.target.copy(centre);camera.position.copy(dir).multiplyScalar(dist).add(centre);camera.updateProjectionMatrix();orbit.update();userMoved=false;repaint();
}
function resize(){if(!renderer||!camera||(host&&!object))return;dimensions();if(!object){camera.updateProjectionMatrix();return}if(!userMoved)orbitDefault();else{camera.updateProjectionMatrix();repaint()}}
function zoom(f){
 if(!object)return;
 if(rawMode){
  const next=T.MathUtils.radToDeg(2*Math.atan(Math.tan(T.MathUtils.degToRad(camera.fov/2))*f));
  camera.fov=T.MathUtils.clamp(next,1,110);camera.updateProjectionMatrix();userMoved=true;repaint();return;
 }
 userMoved=true;const diff=camera.position.clone().sub(orbit.target);diff.setLength(T.MathUtils.clamp(diff.length()*f,orbit.minDistance,orbit.maxDistance));camera.position.copy(orbit.target).add(diff);orbit.update();repaint();
}
$("plus").onclick=()=>zoom(.82);$("minus").onclick=()=>zoom(1/.82);
$("reset").onclick=()=>{if(!object)return;orbitDefault()};
const pointers=new Map();let pinch=0;
function pinchDistance(){const ps=[...pointers.values()];return ps.length===2?Math.hypot(ps[0].x-ps[1].x,ps[0].y-ps[1].y):0}
canvas.addEventListener("pointerdown",e=>{if(!(rawMode&&e.pointerType==='touch'))return;pointers.set(e.pointerId,{x:e.clientX,y:e.clientY});pinch=pinchDistance()});
canvas.addEventListener("pointermove",e=>{if(!pointers.has(e.pointerId))return;pointers.set(e.pointerId,{x:e.clientX,y:e.clientY});const newDist=pinchDistance();
 if(newDist&&pinch){zoom(pinch/newDist);pinch=newDist;return}pinch=newDist;});
for(const k of ["pointerup","pointercancel","lostpointercapture"])canvas.addEventListener(k,e=>{pointers.delete(e.pointerId);pinch=pinchDistance()});
canvas.addEventListener("wheel",e=>{if(rawMode){e.preventDefault();zoom(Math.exp(Math.sign(e.deltaY)*.08))}},{passive:false});
canvas.addEventListener("keydown",e=>{if(!object)return;
 if(e.key==="Home"){e.preventDefault();$("reset").click();return}if(["=","+","-","_"].includes(e.key)){e.preventDefault();zoom(["=","+"].includes(e.key)?.85:1/.85);return}
 const moves={ArrowLeft:[-.12,0],ArrowRight:[.12,0],ArrowUp:[0,-.12],ArrowDown:[0,.12]};if(!moves[e.key])return;e.preventDefault();const [x,y]=moves[e.key];
 userMoved=true;keyboardOrbit=true;
 const offset=camera.position.clone().sub(orbit.target).applyQuaternion(orbit._quat);
 const sp=new T.Spherical().setFromVector3(offset);
 sp.theta+=x;sp.phi+=y;sp.makeSafe();
 camera.position.setFromSpherical(sp).applyQuaternion(orbit._quatInverse).add(orbit.target);
 orbit.update();repaint();keyboardOrbit=false;
});

function disposeObject(model) {
  if(!model)return;
  const geometries=new Set(),materials=new Set(),textures=new Set(),images=new Set();
  model.traverse(node=>{if(!node.isMesh)return;geometries.add(node.geometry);for(const m of [node.material].flat())materials.add(m)});
  for(const material of materials){for(const value of Object.values(material))if(value?.isTexture)textures.add(value);material.dispose()}
  for(const texture of textures){images.add(texture.image);texture.dispose()}
  for(const image of images)image?.close?.();
  for(const geometry of geometries){geometry.dispose();geometry.boundsTree=null}
}
function parkModel() {
  exhibitViews.hide();stopTrace(false);
  if(rawMode)applyRaw(false);
  if(object){scene.remove(object);disposeObject(object)}
  object=null;orbitCenter=null;inspected=null;box=null;fitPoints=[];macroDistance=0;interacting=false;keyboardOrbit=false;
  touchTap=null;pointers.clear();pinch=0;textureMode='native';
  if($('traceTextureMode'))$('traceTextureMode').hidden=true;
  for(const key of ['asset','modelSha256','traceDimensions','traceSamples'])delete document.body.dataset[key];
  document.body.dataset.ready='false';document.body.dataset.failed='false';
  canvas.hidden=true;still.hidden=true;still.removeAttribute('src');
  $('gesture').hidden=true;announce('');
  renderer?.renderLists.dispose();
}
async function openModel(entry, current=()=>true) {
  if(host){
    active={...entry.catalog};hostEntry=entry;
    $('assetName').textContent=active.name;
  }
  const state=document.body.dataset;
  exhibitViews.hide();
  state.asset=active.id;state.view='-1';state.variant='standard';state.ready='false';
  state.traceMode='off';state.samples=state.traceSamples='0';
  const actions=[...controls,$('trace'),$('clay')];
  for(const b of actions)b.disabled=true;
  still.src=host?new URL('../'+entry.preview,location.href):$('previewData').textContent.trim();still.hidden=false;canvas.hidden=true;
  $('gesture').hidden=false;announce('正在打开模型');
  try{
    const response=await fetch(active.id+'.bin');
    if(!response.ok)throw Error('Model unavailable');
    const stream=response.body.getReader(),chunks=[];
    let count=0;
    for(;;){
      const {done,value}=await stream.read();
      if(done)break;
      chunks.push(value);count+=value.length;
      announce('载入模型  '+Math.min(100,Math.round(count/active.size*100))+'%');
    }
    const packed=new Uint8Array(await new Blob(chunks).arrayBuffer());
    announce('正在解析模型');
    if(!current())return;
    const bytes=gunzipSync(packed).slice().buffer;
    if(crypto.subtle){
      const digest=await crypto.subtle.digest('SHA-256',bytes);
      const sha=Array.from(new Uint8Array(digest),n=>n.toString(16).padStart(2,'0')).join('');
      if(!current())return;
      if(sha!==active.sha256)throw Error('模型校验失败');
      state.modelSha256=sha;
    }
    if(!renderer)initGL();
    const gltf=await new GLTFLoader().parseAsync(bytes,'');
    if(!current()){disposeObject(gltf.scene);return}
    object=gltf.scene;
    const materials=new Set(),max=Math.min(12,renderer.capabilities.getMaxAnisotropy());
    object.traverse(o=>{
      if(!o.isMesh)return;
      for(const m of [o.material].flat()){
        materials.add(m);
        for(const map of [m.map,m.normalMap])if(map){map.anisotropy=max;map.needsUpdate=true}
      }
      o.raycast=acceleratedRaycast;
      if(!o.geometry.boundsTree)o.geometry.boundsTree=new MeshBVH(o.geometry,{strategy:CENTER,maxLeafTris:12,indirect:true});
    });
    state.colorMaps=String([...materials].filter(m=>m.map?.image).length);
    state.normalMaps=String([...materials].filter(m=>m.normalMap?.image).length);
    scene.add(object);object.updateMatrixWorld(true);box=new T.Box3().setFromObject(object);
    radius=Math.max(.001,box.getBoundingSphere(new T.Sphere()).radius);
    orbitCenter=box.getCenter(new T.Vector3());active.orbitShell=makeStudyShell(object,orbitCenter,radius);
    const sampled=new Map();
    object.traverse(node=>{
      if(!node.isMesh)return;
      const pos=node.geometry.getAttribute('position'),matrices=sampled.get(pos)||[];
      if(!pos||matrices.some(m=>m.equals(node.matrixWorld)))return;
      matrices.push(node.matrixWorld.clone());sampled.set(pos,matrices);
      const stride=Math.max(1,Math.floor(pos.count/3000));
      for(let i=0;i<pos.count;i+=stride)fitPoints.push(new T.Vector3().fromBufferAttribute(pos,i).applyMatrix4(node.matrixWorld));
    });
    applyRaw(hostEntry?.raw??true);canvas.hidden=false;dimensions();orbitDefault();still.hidden=true;announce('');
    for(const b of actions)b.disabled=false;
    state.ready='true';state.failed='false';
    exhibitViews.ready();
  }catch(err){
    if(!current())return;
    exhibitViews.hide();
    console.error(err);canvas.hidden=true;still.hidden=false;$('gesture').hidden=true;
    announce('当前为静态预览。请检查网络与 WebGL 2 支持后刷新。');state.failed='true';if(host)throw err;
  }
}
canvas.addEventListener('webglcontextlost',e=>{e.preventDefault();stopTrace(false);exhibitViews.hide();canvas.hidden=true;still.hidden=false;announce('三维显示已中断，重新打开本页可恢复。');host?.lost('三维图形上下文已中断。')});
window.addEventListener('pagehide',event=>{if(!event.persisted)stopTrace(false)});
const clay=new T.MeshStandardMaterial({color:0xafa99e,roughness:0.92,metalness:0});
$('clay').onclick=()=>{
  if(!object)return;
  scene.overrideMaterial=scene.overrideMaterial?null:clay;
  $('clay').setAttribute('aria-pressed', String(!!scene.overrideMaterial));
  $('clay').textContent=scene.overrideMaterial?'看木纹':'看灰模';
  repaint();
};
if(host)host.start({open:openModel,park:parkModel});
else openModel();
})();
