import fs from 'node:fs';
import crypto from 'node:crypto';
const bundle=JSON.parse(fs.readFileSync('sylva-source.json','utf8'));
for(const file of [...bundle.files,...bundle.assets]) {
  const path=file.code ? `vendor/threeui/${file.path}` : file.path;
  const hash=crypto.createHash('sha256').update(fs.readFileSync(path)).digest('hex');
  if(hash!==file.sha256) throw Error(`Source mismatch: ${path}`);
  console.log(`Verified ${path}`);
}
for(const name of ['LandingPageFrame.tsx','pageTypography.ts','pageRecipes.ts']) {
  const original=bundle.files.find(f=>f.path.endsWith(name));
  const hash=crypto.createHash('sha256').update(fs.readFileSync(`src/threeui/${name}`)).digest('hex');
  if(hash!==original.sha256)throw Error(`Active source mismatch: ${name}`);
}
const landing=bundle.files.find(f=>f.path.endsWith('LandingPages.tsx')).code;
const start=landing.indexOf('export function SylvaHero(');
const exact=landing.slice(start,landing.indexOf('\n}',start)+2);
if(!fs.readFileSync('src/threeui/SylvaHero.tsx','utf8').includes(exact))throw Error('Active SylvaHero differs from registered function');
console.log('Verified active SylvaHero function and supporting source files.');
