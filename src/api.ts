export type Patient={patient_id:string;age:number;gender:string;admission_type:string;risk_probability:number;risk_level:string;split:string;flags:string[];[key:string]:any};
export function apiErrorMessage(body:unknown,status:number):string{
  const detail=(body as {detail?:unknown}|null)?.detail;
  if(typeof detail==='string')return detail;
  if(Array.isArray(detail)){
    const messages=detail.map((issue:any)=>{
      const message=typeof issue?.msg==='string'?issue.msg.replace(/^Value error, /,''):'Invalid value';
      const field=Array.isArray(issue?.loc)?issue.loc.filter((part:unknown)=>part!=='body').join(' → ').replaceAll('_',' '):'';
      return field?`${field}: ${message}`:message;
    });
    if(messages.length)return [...new Set(messages)].join('. ');
  }
  return `Request failed (${status}). Please try again.`;
}
export async function api<T=any>(path:string,options?:RequestInit):Promise<T>{
  const response=await fetch(`/api${path}`,options);
  if(!response.ok){let message=`Request failed (${response.status}). Please try again.`;try{message=apiErrorMessage(await response.json(),response.status)}catch{}throw new Error(message)}
  return response.json();
}
export const percent=(n:number)=>`${(n*100).toFixed(1)}%`;
export const number=(n:number)=>new Intl.NumberFormat('en-IN').format(n);
export const display=(n:unknown,digits=1)=>typeof n==='number'?n.toFixed(digits):'Unavailable';
