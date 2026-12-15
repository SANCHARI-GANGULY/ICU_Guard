import { lazy, Suspense, useCallback, useEffect, useState } from 'react';
import { api } from './api';
import { SiteHeader, type SiteView } from './components/SiteHeader';
import ClinicalWorkspace from './components/ClinicalWorkspace';
const Home=lazy(()=>import('./components/OperationalHome'));
function route():SiteView{const key=location.hash.slice(1);return key==='dashboard'?'overview':['patients','entry','alerts'].includes(key)?key as SiteView:'home'}
export default function ClinicalApp(){
  const [view,setView]=useState<SiteView>(route),[snapshot,setSnapshot]=useState<any>(),[error,setError]=useState('');
  const refresh=useCallback(async()=>{try{const data=await api('/clinical/dashboard');setSnapshot(data);setError('')}catch(e){setError((e as Error).message)}},[]);
  useEffect(()=>{refresh();const timer=setInterval(refresh,5000);return()=>clearInterval(timer)},[refresh]);
  useEffect(()=>{const change=()=>{setView(route());window.scrollTo(0,0)};addEventListener('hashchange',change);return()=>removeEventListener('hashchange',change)},[]);
  useEffect(()=>{document.title=`${view==='home'?'Patient intelligence':view==='overview'?'Central dashboard':view==='entry'?'Clinical entry':view==='patients'?'Patients':'Doctor alerts'} | ICUGuard`},[view]);
  const go=useCallback((next:SiteView)=>{const safe=['home','overview','patients','entry','alerts'].includes(next)?next:'home';location.hash=safe==='overview'?'dashboard':safe;setView(safe as SiteView);window.scrollTo(0,0)},[]);
  if(view==='home')return <Suspense fallback={<div className="home-loading">ICU<span>Guard</span></div>}><Home go={go} records={snapshot?.total||0}/></Suspense>;
  return <div className={`app-shell clinical-shell operational-shell view-${view}`}><SiteHeader view={view} go={go} alerts={snapshot?.open_alerts}/><ClinicalWorkspace view={view} go={go} snapshot={snapshot} refresh={refresh} error={error}/></div>;
}
