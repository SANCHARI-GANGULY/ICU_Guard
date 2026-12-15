export function currentLocal(date=new Date()):string{
  return new Date(date.getTime()-date.getTimezoneOffset()*60000).toISOString().slice(0,16);
}

export function measurementTimeError(value:string,now=new Date()):string{
  const measured=new Date(value);
  if(!value||!Number.isFinite(measured.getTime()))return 'Enter a valid measurement date and time.';
  if(measured.getTime()>now.getTime()+5*60_000)return 'Measurement time cannot be in the future. Choose the actual measurement time, or select Use current time.';
  return '';
}
