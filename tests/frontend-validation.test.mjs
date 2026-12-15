import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import assert from 'node:assert/strict';
import ts from 'typescript';

async function loadTypeScript(path) {
  const source=readFileSync(new URL(path,import.meta.url),'utf8');
  const {outputText}=ts.transpileModule(source,{compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.ESNext}});
  return import(`data:text/javascript;base64,${Buffer.from(outputText).toString('base64')}`);
}
const {apiErrorMessage}=await loadTypeScript('../src/api.ts');
const {currentLocal,measurementTimeError}=await loadTypeScript('../src/observationTime.ts');

test('server validation errors display a message without patient payloads',()=>{
  const body={detail:[{loc:['body'],msg:'Value error, Measurement time cannot be in the future',input:{entered_by:'PRIVATE STAFF',notes:'PRIVATE NOTE'},ctx:{error:{}}}]};
  assert.equal(apiErrorMessage(body,422),'Measurement time cannot be in the future');
  assert.equal(apiErrorMessage({detail:[{loc:['body','values','spo2'],msg:'Input should be less than or equal to 100'}]},422),'values → spo2: Input should be less than or equal to 100');
  assert.equal(apiErrorMessage({detail:'Patient not found'},404),'Patient not found');
  assert.equal(apiErrorMessage(null,500),'Request failed (500). Please try again.');
});

test('local datetime input round-trips without a second timezone shift',()=>{
  for(const zone of ['Asia/Kolkata','UTC','America/New_York']){
    const old=process.env.TZ;
    try{
      process.env.TZ=zone;
      const instant=new Date('2026-12-14T17:16:00.000Z');
      assert.equal(new Date(currentLocal(instant)).toISOString(),instant.toISOString());
      if(zone==='Asia/Kolkata')assert.equal(currentLocal(instant),'2026-12-14T22:46');
    }finally{if(old===undefined)delete process.env.TZ;else process.env.TZ=old;}
  }
});

test('future measurement time is rejected while current and historical times are allowed',()=>{
  const now=new Date('2026-12-14T17:16:00.000Z');
  assert.equal(measurementTimeError(currentLocal(now),now),'');
  assert.equal(measurementTimeError(currentLocal(new Date(now.getTime()-3600_000)),now),'');
  assert.equal(measurementTimeError(currentLocal(new Date(now.getTime()+300_000)),now),'');
  assert.match(measurementTimeError(currentLocal(new Date(now.getTime()+360_000)),now),/Use current time/);
  assert.match(measurementTimeError('',now),/valid measurement/);
  assert.match(measurementTimeError('invalid',now),/valid measurement/);
});
