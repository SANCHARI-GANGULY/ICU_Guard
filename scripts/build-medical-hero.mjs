// A deliberate derivative of the user's registered ThreeUI Sylva source.
// Preserve its authored composition, reveal system, dock and liquid shaders;
// replace botanical geometry and marketing content with ICUGuard's medical world.
import fs from 'node:fs';
const original=fs.readFileSync('public/landing-pages/inner-green-3d.html','utf8');
const scripts=[...original.matchAll(/<script(?:\s[^>]*)?>[\s\S]*?<\/script>/g)];
let page=original.slice(0,scripts[3].index);
const sceneSource=scripts[3][0];
const ui=sceneSource.slice(sceneSource.indexOf('(function () {'),sceneSource.indexOf('  if (!window.THREE)'));
page+=`<script>${ui}\nfunction clamp01(x) { return x < 0 ? 0 : (x > 1 ? 1 : x); }\nfunction burstAt() {}\nready();\n})();</script>\n<script src="icuguard-dna-scene.js"></script></body></html>`;
page=page.replace('<title>Sylva — Into the living world</title>','<title>ICUGuard — Every signal. A human story.</title>')
  .replace('Restoring wild places through patient design, native planting, and a deeper kind of stewardship.','ICUGuard brings ICU patient records, mortality-risk estimates and thoughtful review into one place.')
  .replace(/<link rel="icon"[^>]+>/,'<link rel="icon" href="/favicon.svg">')
  .replace('</head>','<link href="https://fonts.googleapis.com/css2?family=Google+Sans:wght@300;400;500;600;700&display=swap" rel="stylesheet"><link rel="stylesheet" href="icuguard-medical.css"></head>')
  .replace('aria-label="Sylva — home"','aria-label="ICUGuard home"')
  .replace('>SYLVA<','>ICUGUARD<')
  .replace('Step into</i>','Every signal.</i>').replace('the living world</i>','A human story.</i>')
  .replace('We restore wild places through patient design, native planting, and a deeper kind of stewardship.','A calmer way to understand ICU patient data. Explore vital summaries, discover patterns, and bring review into focus.')
  .replace('Explore the work','Open dashboard')
  .replace('aria-label="Play the film"','aria-label="Pause DNA animation" aria-pressed="false" disabled')
  .replace('inner-green-assets/card-ethos.jpg','/images/icu-room.jpg')
  .replace('A cushion of moss grown over lichen-crusted stones','An intensive care room with patient monitoring equipment')
  .replace('Our Ethos','The patient comes first').replace('Let the wild lead.','See the whole picture.')
  .replace('Read about Sylva','Explore patient records')
  .replace('Canopy restored','Central patient care').replace('282 ha','One connected record')
  .replace('Native species','Department updates').replace('43 mapped','Nursing · Blood · ECG')
  .replace('Field Note 07','Designed for awareness').replaceAll('After the Rain','From signal to insight')
  .replace('inner-green-assets/card-ecostove.jpg','/images/patient-monitor.jpg')
  .replace('Moss-covered boulders in a misty grove','A bedside medical monitor, shown as editorial photography')
  .replace('Open field note: From signal to insight','Enter clinical observations')
  .replace('Discover<span','Explore ICUGuard<span');
// Keep the native dock behavior; replace all tree/leaf icons with clinical linework.
page=page.replace(/(<a class="dock-item dock-mark"[\s\S]*?>)[\s\S]*?<\/a>/,'$1<span>Home</span></a>')
  .replace('<span>Grove</span>','<span>Patients</span>')
  .replace('<span>Habitats</span>','<span>Alerts</span>')
  .replace('<span>Journal</span>','<span>Clinical entry</span>')
  .replace('<span>Enter</span>','<span>Dashboard</span>');
page=page.replace('class="dock-item is-active"','class="dock-item"');
page=page.replace(/<svg viewBox="0 0 (?:16 16|24 24)"[^>]*>[\s\S]*?<\/svg>/g,match=>match.includes('path d="M8 14V9"')||match.includes('path d="M12 21v-7"')?'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.4"><path d="M4 12h5l2-6 3 12 2-6h4"/></svg>':match);
page=page.replace('<div class="dock-wrap">','<a class="medical-wordmark" href="#" data-route="home">ICU<span>Guard</span></a><span class="medical-edition">Patient intelligence, thoughtfully connected.</span><div class="dock-wrap">')
  .replace('<h1 class="headline"','<p class="medical-eyebrow">A little more clarity. A little more care.</p><h1 class="headline"')
  .replace('</main>','<span class="motion-caption">A closer look at the science of care</span><span class="hero-footnote">An academic exploration in patient awareness</span></main>');
const bridge=`<script>
(function(){
function route(view){parent.postMessage({type:'icuguard:navigate',view:view},location.origin)}
var routes=['home','patients','alerts','entry','overview'];
document.querySelectorAll('[data-dock]').forEach(function(el,i){el.addEventListener('click',function(e){e.preventDefault();route(routes[i])})});
document.querySelector('.medical-wordmark').addEventListener('click',function(e){e.preventDefault();route('home')});
document.querySelector('.liquid-button--explore').addEventListener('click',function(){route('overview')});
document.querySelector('.knob--about').addEventListener('click',function(){route('patients')});
document.querySelector('.card--stove .knob').addEventListener('click',function(){route('entry')});
document.querySelector('.scroll').addEventListener('click',function(e){e.preventDefault();parent.postMessage({type:'icuguard:discover'},location.origin)});
})();</script>`;
page=page.replace('</body>',bridge+'</body>');
fs.writeFileSync('public/landing-pages/icuguard-medical.html',page);
console.log('Built source-derived ThreeUI medical homepage with original DNA scene.');
