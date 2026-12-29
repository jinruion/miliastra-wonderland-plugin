// Tools run entirely inside the exported page. Only edits, never local files, enter the save.
let chosen=new Set([0]),anchors=[],sampling=false;
const originals=[],models=new Map(),offsets=['ax','ay','az'];
function choose(i,extend=false){
  if(!extend)chosen.clear();
  if(extend&&chosen.size>1&&chosen.has(i)){chosen.delete(i);index=[...chosen].at(-1)}
  else {chosen.add(i);index=i}
  offsets.forEach(k=>el(k).value=0);
}
function selectHit(i,event,ray,depth){
  choose(i,!sampling&&(event.shiftKey||event.ctrlKey||event.metaKey));
  if(!sampling)return;
  const p=camera.position.clone().addScaledVector(ray,depth).applyMatrix4(obj().matrixWorld.clone().invert());
  [p.x,p.y,-p.z].forEach((v,j)=>el(offsets[j]).value=Number(v.toFixed(6)));
  sampleMode(false);
}
el('multi').onclick=()=>{
  const ids=matches();if(!ids.length)return;
  choose(ids.includes(index)?index:ids[0]);chosen=new Set(ids);form()
};
el('single').onclick=()=>{choose(index);form()};
function sampleMode(active){
  sampling=active;el('samplePoint').textContent=active?'取消取点':'表面取点';
  renderer.domElement.style.cursor=active?'crosshair':'';
}
el('samplePoint').onclick=()=>sampleMode(!sampling);
el('attachment').hidden=!bound;
el('addAnchor').onclick=()=>{
  const name=el('anchorName').value.trim(),offset=offsets.map(k=>el(k).valueAsNumber);
  const {template,parts}=bound.ids[group];
  if(!name||!offset.every(Number.isFinite)||anchors.some(a=>a.template===template&&a.name===name)){
    statusText('请检查挂接点名称、重名和偏移');return
  }
  change(()=>anchors.push({template,decoration:parts[index],name,offset}));
  sampleMode(false);el('anchorName').value=''
};
function toolForm(){
  loadSurface();
  if(!bound)return;
  el('points').replaceChildren();
  anchors.forEach((a,i)=>{
    if(a.template!==bound.ids[group].template)return;
    const row=document.createElement('div'),b=document.createElement('button');
    b.textContent='移除';b.onclick=()=>change(()=>anchors.splice(i,1));
    row.append(a.name+' · '+current().parts[bound.ids[group].parts.indexOf(a.decoration)].name+' ',b);
    el('points').append(row)
  })
}
function loadSurface(){
  const host=el('target').value==='host',s=(host?current().host_surface:part().surface)||{};
  el('overrides').hidden=!host;
  el('fill').value=s.fill||'';el('finish').value=s.mode||'';
  for(const key of ['metallic','smoothness'])el(key).value=s[key]??0;
  for(const key of ['override_fill','override_finish'])el(key).checked=!!s[key];
}
el('target').onchange=loadSurface;
el('setSurface').onclick=()=>{
  const host=el('target').value==='host',s={};
  if(el('fill').value){
    s.fill=el('fill').value;
    if(host&&el('override_fill').checked)s.override_fill=true
  }
  if(el('finish').value){
    s.mode=el('finish').value;
    for(const k of ['metallic','smoothness']){
      s[k]=el(k).valueAsNumber;
      if(!Number.isFinite(s[k])||!el(k).reportValidity()){statusText('请填写 0 到 100 之间的百分比');return}
    }
    if(host&&el('override_finish').checked)s.override_finish=true
  }
  change(()=>{
    const set=(o,k)=>{if(Object.keys(s).length)o[k]={...s};else delete o[k]};
    if(host)set(current(),'host_surface');else chosen.forEach(i=>set(current().parts[i],'surface'))
  });
};
function applyFinish(m,host,part){
  const fill=host?.override_fill?host.fill:part?.fill,s=host?.override_finish?host:part;
  if(fill)m.color.lerp(new T.Color(fill==='ice'?0x9fe6ff:0x87837e),.55);
  if(!m.isMeshStandardMaterial)return;
  const b=m.userData,add=s?.mode==='add';
  m.metalness=s?.mode?Math.min(1,(add?b.metal??0:0)+s.metallic/100):b.metal??0;
  m.roughness=s?.mode?Math.max(0,(add?b.rough??.78:1)-s.smoothness/100):b.rough??.78;
}
el('mirror').onclick=()=>{
  const axis=el('plane').selectedIndex;
  for(const i of chosen){
    const id=objects[group][i].userData.templateId;
    if(![10009001,10009002,10009003,10009008].includes(id)&&!(id===10009009&&axis!==1)){
      statusText(current().parts[i].name+' 未确认在此方向对称，未修改选区');return
    }
  }
  change(()=>chosen.forEach(i=>{
    const p=current().parts[i];p.position_m[axis]*=-1;
    // S R S is a proper rotation. The right reflection leaves a symmetric primitive intact.
    p.rotation_deg=p.rotation_deg.map((v,k)=>k===axis?v:-v)
  }))
};

// Fixed-size screen axes follow the camera. Rotation edits the authored YXZ Euler channels.
const handles=el('handles'),handleData=[];
let drag=null;
function project(v){
  const n=v.clone().project(camera);
  return [(n.x+1)*view.clientWidth/2,(1-n.y)*view.clientHeight/2,n.z]
}
function svg(tag,attributes,parent){
  const item=document.createElementNS('http://www.w3.org/2000/svg',tag);
  for(const key in attributes)item.setAttribute(key,attributes[key]);
  parent.append(item);return item
}
updateGizmo=()=>{
  handles.replaceChildren();
  if(!objects[group]?.[index]?.visible||!el('mode').value)return;
  const p=obj().position,[x,y,z]=project(p);
  if(Math.abs(z)>1)return;
  axes.forEach((name,k)=>{
    const [u,v]=project(p.clone().addScaledVector(new T.Vector3().setComponent(k,k===2?-1:1),.01));
    const dx=u-x,dy=v-y,len=Math.hypot(dx,dy);
    if(len<.0001)return;
    const endX=x+dx*84/len,endY=y+dy*84/len,color=['#ff817a','#8de09c','#77bfff'][k];
    const g=svg('g',{'data-axis':k},handles);
    svg('line',{x1:x,y1:y,x2:endX,y2:endY,stroke:color,'stroke-width':4},g);
    svg('circle',{cx:endX,cy:endY,r:13,fill:color},g);
    svg('text',{x:endX,y:endY+4},g).textContent=name;
    handleData[k]={dx:dx/len,dy:dy/len,pixels:100*len}
  })
};
el('mode').onchange=updateGizmo;
handles.onpointerdown=e=>{
  if(drag||e.button!==0)return;
  const target=e.target.closest('[data-axis]');if(!target)return;
  const k=Number(target.dataset.axis),mode=el('mode').value;
  const input=el({position_m:'grid',rotation_deg:'angle',scale:'factor'}[mode]);
  const step=input.valueAsNumber;
  if(!Number.isFinite(step)||!input.reportValidity())return;
  e.preventDefault();handles.setPointerCapture(e.pointerId);
  drag={...handleData[k],k,step,mode,id:e.pointerId,x:e.clientX,y:e.clientY,before:snapshot(),
    values:[...chosen].map(i=>[current().parts[i],current().parts[i][mode][k]])}
};
handles.onpointermove=e=>{
  if(!drag||drag.id!==e.pointerId)return;
  const {dx,dy,pixels,k,mode,x,y,step,values}=drag;
  const travel=(e.clientX-x)*dx+(e.clientY-y)*dy;
  let delta=travel/(mode==='position_m'?pixels:mode==='rotation_deg'?1:100);
  if(step)delta=Math.round(delta/step)*step;
  const result=values.map(([,n])=>mode==='scale'?n*(1+delta):n+delta);
  if(result.some(n=>!Number.isFinite(n)||Math.abs(n)>1e6||(mode==='scale'&&Math.fround(n)<=0)))return;
  values.forEach(([p],j)=>p[mode][k]=result[j]);form()
};
function endDrag(e,cancel){
  if(!drag||drag.id!==e.pointerId)return;
  const {before,values,mode,k}=drag;drag=null;
  if(cancel)values.forEach(([p,n])=>p[mode][k]=n);
  commitEdit(before)
}
handles.onpointerup=e=>endDrag(e,false);
handles.onpointercancel=handles.onlostpointercapture=e=>endDrag(e,true);

// Cache geometry and embedded textures per template. Tint and finish belong to the instance.
function checkGlb(buffer){
  const h=new DataView(buffer);
  if(buffer.byteLength<28||h.getUint32(0,true)!==0x46546c67||h.getUint32(4,true)!==2||
     h.getUint32(8,true)!==buffer.byteLength||h.getUint32(16,true)!==0x4e4f534a)throw Error('需要 GLB 2.0');
  const json=JSON.parse(new TextDecoder().decode(new Uint8Array(buffer,20,h.getUint32(12,true))));
  if(json.buffers?.length!==1||json.buffers[0].uri!==undefined||
     json.images?.some(im=>im.uri!==undefined||!Number.isInteger(im.bufferView)||!['image/png','image/jpeg','image/webp'].includes(im.mimeType))||
     json.animations?.length||json.skins?.length||json.nodes?.some(n=>n.camera!==undefined)||
     json.meshes?.some(m=>m.primitives.some(p=>(p.mode??4)!==4||p.targets))||
     (json.extensionsRequired||[]).some(k=>!['KHR_materials_unlit','KHR_texture_transform'].includes(k))){
    throw Error('仅支持内嵌资源的静态三角网格，禁止外部引用')
  }
  if(!json.meshes?.length||!json.scenes?.length)throw Error('缺少网格或场景')
}
function previewInstance(source,original){
  const copy=source.clone(true);
  copy.userData={...original.userData};
  copy.traverse(o=>{
    if(!o.isMesh)return;
    const m=o.material=o.material.clone(),hex=m.color.getHex();
    m.userData={baseRGB:[hex>>16,(hex>>8)&255,hex&255],glow:m.emissive?.getHex(),
      metal:m.metalness,rough:m.roughness};
  });
  return copy
}
function disposePreview(source){
  const resources=new Set();
  source.traverse(o=>{
    if(!o.isMesh)return;
    resources.add(o.geometry);resources.add(o.material);
    for(const value of Object.values(o.material))if(value?.isTexture)resources.add(value)
  });
  resources.forEach(r=>{r.dispose();if(r.isTexture)r.image?.close?.()})
}
function replaceTemplate(id,source){
  const old=models.get(id);
  originals.forEach((row,g)=>row.forEach((o,i)=>{
    if(o.userData.templateId!==id)return;
    const current=objects[g][i];
    roots[g].remove(current);
    if(current!==o)current.traverse(m=>{if(m.isMesh)m.material.dispose()});
    objects[g][i]=source?previewInstance(source,o):o;
    roots[g].add(objects[g][i])
  }));
  if(old)disposePreview(old);
  if(source)models.set(id,source);else models.delete(id)
}
el('local').onchange=async event=>{
  const input=event.target,files=[...input.files],selected=obj().userData.templateId;
  input.disabled=el('unload').disabled=true;
  const failed=[];
  try{
    for(const file of files){
      try{
        if(file.size>64*1024*1024||!/\.glb$/i.test(file.name))throw Error('需要不超过 64 MiB 的 GLB');
        const match=/^(\d+)\.glb$/i.exec(file.name),id=match?Number(match[1]):files.length===1?selected:null;
        if(!originals.some(row=>row.some(o=>o.userData.templateId===id)))throw Error('找不到对应模型编号');
        const data=await file.arrayBuffer();checkGlb(data);
        const gltf=await new Promise((ok,fail)=>new T.GLTFLoader().parse(data,'',ok,fail));
        let mesh=false;
        gltf.scene.traverse(o=>{if(o.isMesh)mesh=true});
        if(!mesh)throw Error('当前场景没有三角网格');
        replaceTemplate(id,gltf.scene)
      }catch(e){failed.push(file.name+' · '+e.message)}
    }
  }finally{
    input.value='';input.disabled=el('unload').disabled=false;
    el('localStatus').textContent=['本页已加载 '+models.size+' 个模型',...failed].join('。');
    sync()
  }
};
el('unload').onclick=()=>{
  for(const id of [...models.keys()])replaceTemplate(id,null);
  el('localStatus').textContent='已恢复默认模型';sync()
};
