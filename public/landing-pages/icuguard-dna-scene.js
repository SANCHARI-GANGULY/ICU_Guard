/* ICUGuard's original medical world. Uses the local Three.js runtime shipped
   with the registered ThreeUI source; no botanical scene or remote models. */
(function () {
  'use strict';
  var canvas = document.getElementById('scene');
  var THREE = window.THREE;
  if (!THREE) return;
  var reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;
  var paused = reduced, visible = true, frameId, last = 0, elapsed = 0;
  var renderer;
  try { renderer = new THREE.WebGLRenderer({canvas:canvas,antialias:true,alpha:true,powerPreference:'low-power'}); }
  catch (_) { document.body.classList.add('scene-fallback'); return; }
  renderer.setPixelRatio(Math.min(devicePixelRatio, 1.7));
  renderer.outputEncoding = THREE.sRGBEncoding;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = .86;
  var scene = new THREE.Scene();
  var camera = new THREE.PerspectiveCamera(37,1,1,6000);
  camera.position.set(0,0,1700);
  scene.add(new THREE.HemisphereLight(0xdceeff,0x182831,.9));
  var key=new THREE.DirectionalLight(0xffffff,1.6); key.position.set(-400,600,800);scene.add(key);
  var rim=new THREE.PointLight(0xb0ddf6,4,2600);rim.position.set(700,180,-100);scene.add(rim);
  var warm=new THREE.PointLight(0xffddca,2.3,2000);warm.position.set(-700,-100,450);scene.add(warm);
  var textureCanvas=document.createElement('canvas'); textureCanvas.width=1024;textureCanvas.height=512;
  var ctx=textureCanvas.getContext('2d'),grad=ctx.createLinearGradient(0,0,0,512);
  grad.addColorStop(0,'#f0f8fc');grad.addColorStop(.25,'#a6b8c5');grad.addColorStop(.48,'#29404e');grad.addColorStop(.52,'#d2e5f4');grad.addColorStop(1,'#243b4a');
  ctx.fillStyle=grad;ctx.fillRect(0,0,1024,512);
  [[70,80,70,250],[310,0,160,220],[770,20,100,300]].forEach(function(r){ctx.fillStyle='#e8f4ff';ctx.fillRect.apply(ctx,r)});
  var environment=new THREE.CanvasTexture(textureCanvas);environment.mapping=THREE.EquirectangularReflectionMapping;
  var pmrem=new THREE.PMREMGenerator(renderer),env=pmrem.fromEquirectangular(environment);scene.environment=env.texture;
  var silver=new THREE.MeshPhysicalMaterial({color:0xcbdde7,metalness:.65,roughness:.24,clearcoat:1,clearcoatRoughness:.2,envMapIntensity:1.3});
  var aqua=new THREE.MeshPhysicalMaterial({color:0x6eabb7,metalness:.4,roughness:.24,clearcoat:1,envMapIntensity:1.4});
  var pearl=new THREE.MeshPhysicalMaterial({color:0xe4e6e8,metalness:.35,roughness:.23,clearcoat:1});
  var rose=new THREE.MeshPhysicalMaterial({color:0xc8a99f,metalness:.32,roughness:.29,clearcoat:1});
  var group=new THREE.Group();scene.add(group);
  var turns=4.8, samples=500, points=[[],[]];
  function point(t,side){
    var angle=t*Math.PI*2*turns+side*Math.PI;
    var radius=94+Math.sin(t*Math.PI)*26;
    return new THREE.Vector3((t-.5)*2220,-240+Math.sin(t*Math.PI*1.25-1)*115+Math.cos(angle)*radius,Math.sin(angle)*radius);
  }
  for(var s=0;s<2;s++)for(var i=0;i<=samples;i++)points[s].push(point(i/samples,s));
  var curves=points.map(function(p){return new THREE.CatmullRomCurve3(p)});
  curves.forEach(function(curve,index){var mesh=new THREE.Mesh(new THREE.TubeGeometry(curve,520,17,12,false),index?silver:aqua);group.add(mesh)});
  var cylinder=new THREE.CylinderGeometry(5.8,5.8,1,10);
  var sphere=new THREE.SphereGeometry(10,12,8), up=new THREE.Vector3(0,1,0);
  var count=96, halves=[new THREE.InstancedMesh(cylinder,pearl,count),new THREE.InstancedMesh(cylinder,rose,count)];
  var joints=new THREE.InstancedMesh(sphere,silver,count*2), dummy=new THREE.Object3D();
  for(var j=0;j<count;j++){
    var t=(j+.4)/count,a=point(t,0),b=point(t,1),mid=a.clone().lerp(b,.5);
    [a,b].forEach(function(p,index){
      var center=p.clone().lerp(mid,.5),direction=mid.clone().sub(p),length=direction.length();
      dummy.position.copy(center);dummy.scale.set(1,length,1);dummy.quaternion.setFromUnitVectors(up,direction.normalize());dummy.updateMatrix();halves[index].setMatrixAt(j,dummy.matrix);
      dummy.position.copy(p);dummy.scale.setScalar(1);dummy.quaternion.identity();dummy.updateMatrix();joints.setMatrixAt(j*2+index,dummy.matrix);
    });
  }
  halves.forEach(function(m){group.add(m)});group.add(joints);
  group.rotation.z=.30;group.position.set(-30,-90,0);
  var pointCount=180, positions=new Float32Array(pointCount*3);
  for(var n=0;n<pointCount;n++){positions[n*3]=(Math.random()-.5)*2600;positions[n*3+1]=(Math.random()-.5)*1500;positions[n*3+2]=(Math.random()-.5)*500-200;}
  var particlesGeometry=new THREE.BufferGeometry();particlesGeometry.setAttribute('position',new THREE.BufferAttribute(positions,3));
  var particles=new THREE.Points(particlesGeometry,new THREE.PointsMaterial({color:0xc5e4f1,size:1.5,transparent:true,opacity:.4,depthWrite:false}));scene.add(particles);
  var orb=new THREE.Mesh(new THREE.SphereGeometry(9,16,12),new THREE.MeshBasicMaterial({color:0xffedc7}));group.add(orb);
  var target={x:0,y:0},pointer={x:0,y:0}, narrow=false;
  function resize(){var w=canvas.clientWidth,h=canvas.clientHeight;narrow=w<900;renderer.setSize(w,h,false);camera.aspect=w/h;camera.updateProjectionMatrix();camera.position.z=narrow?1900:1700;group.scale.setScalar(narrow?.85:1);group.position.y=narrow?-150:-90;}
  function move(e){target.x=(e.clientX/innerWidth-.5);target.y=(e.clientY/innerHeight-.5);}
  function frame(now){frameId=requestAnimationFrame(frame);if(!visible)return;var dt=last?Math.min((now-last)/1000,.05):0;last=now;if(!paused)elapsed+=dt;
    pointer.x+=(target.x-pointer.x)*.035;pointer.y+=(target.y-pointer.y)*.035;
    group.rotation.x=reduced?0:Math.sin(elapsed*.18)*.13+pointer.y*.08;
    group.rotation.y=reduced?0:Math.sin(elapsed*.12)*.12+pointer.x*.11;
    group.position.x=-30+pointer.x*13;orb.position.copy(point((elapsed*.024)%1,0));particles.rotation.z=elapsed*.004;
    renderer.render(scene,camera);
  }
  addEventListener('resize',resize);addEventListener('pointermove',move,{passive:true});
  document.addEventListener('visibilitychange',function(){visible=!document.hidden;last=0});
  var motionButton=document.querySelector('.liquid-button--play');
  function syncMotion(){motionButton.setAttribute('aria-label',paused?'Play DNA animation':'Pause DNA animation');motionButton.setAttribute('aria-pressed',String(paused));motionButton.querySelector('path').setAttribute('d',paused?'M8 5.2v13.6L19 12z':'M7 5h3v14H7z M14 5h3v14h-3z');document.querySelector('.motion-caption').textContent=paused?'Motion paused':'A closer look at the science of care';}
  motionButton.addEventListener('click',function(){paused=!paused;syncMotion()});syncMotion();motionButton.disabled=false;document.body.setAttribute('data-medical-ready','true');
  addEventListener('pagehide',function(){cancelAnimationFrame(frameId);scene.traverse(function(o){if(o.geometry)o.geometry.dispose();if(o.material){var ms=Array.isArray(o.material)?o.material:[o.material];ms.forEach(function(m){m.dispose()})}});environment.dispose();env.dispose();pmrem.dispose();renderer.dispose();removeEventListener('resize',resize);removeEventListener('pointermove',move)});
  resize();frame(0);
})();
