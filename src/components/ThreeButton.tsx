import { type ButtonHTMLAttributes } from 'react';
// Native DOM control, using the authored Sylva dock geometry and light-tracking treatment.
export function ThreeButton({children,className='',...props}:ButtonHTMLAttributes<HTMLButtonElement>) {
  return <button {...props} className={`three-control ${className}`} onPointerMove={e=>{
    const r=e.currentTarget.getBoundingClientRect();
    e.currentTarget.style.setProperty('--pointer-x',`${e.clientX-r.left}px`);
    props.onPointerMove?.(e);
  }}>{children}</button>;
}
