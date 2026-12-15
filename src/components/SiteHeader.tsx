import { ArrowUpRight, Bell, Menu, X } from 'lucide-react';
import { useState } from 'react';
import { ThreeButton as Button } from './ThreeButton';
export type SiteView='home'|'overview'|'patients'|'entry'|'alerts'|'model'|'data';
const links:{view:SiteView;label:string}[]=[{view:'home',label:'Home'},{view:'overview',label:'Dashboard'},{view:'patients',label:'Patients'},{view:'entry',label:'Clinical entry'},{view:'alerts',label:'Doctor alerts'}];
export function SiteHeader({view,go,alerts=0}:{view:SiteView;go:(view:SiteView)=>void;alerts?:number}){
  const [open,setOpen]=useState(false);
  const navigate=(next:SiteView)=>{setOpen(false);go(next)};
  return <header className="site-header"><a className="site-wordmark" href="#home" onClick={e=>{e.preventDefault();navigate('home')}}>ICU<span>Guard</span></a><nav className={`site-dock ${open?'expanded':''}`} aria-label="Main navigation">{links.map(link=><Button key={link.view} className={view===link.view?'selected':''} onClick={()=>navigate(link.view)} aria-current={view===link.view?'page':undefined}>{link.label}{link.view==='alerts'&&alerts>0&&<i className="dock-alert-dot"/>}</Button>)}</nav><div className="site-header-end"><span className="research-status"><i/>Central patient workspace</span><Button className="site-patient-shortcut" onClick={()=>navigate('patients')}>Patient records <ArrowUpRight size={15}/></Button><Button className="site-menu" aria-label={open?'Close navigation':'Open navigation'} aria-expanded={open} onClick={()=>setOpen(v=>!v)}>{open?<X size={20}/>:<Menu size={20}/>}</Button></div></header>
}
