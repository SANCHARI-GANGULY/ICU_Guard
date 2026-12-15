"use client";
import { memo } from 'react';
import { AnimatePresence, motion, useReducedMotion, type DOMMotionComponents, type MotionProps, type Variants } from 'motion/react';
const cn = (...values: (string | false | undefined)[]) => values.filter(Boolean).join(' ');
type AnimationType = 'text' | 'word' | 'character' | 'line';
type AnimationVariant = 'fadeIn' | 'blurIn' | 'blurInUp' | 'blurInDown' | 'slideUp' | 'slideDown' | 'slideLeft' | 'slideRight' | 'scaleUp' | 'scaleDown';
const motionElements = { article:motion.article, div:motion.div, h1:motion.h1, h2:motion.h2, h3:motion.h3, h4:motion.h4, h5:motion.h5, h6:motion.h6, li:motion.li, p:motion.p, section:motion.section, span:motion.span } as const;
type MotionElementType = Extract<keyof DOMMotionComponents, keyof typeof motionElements>;
interface TextAnimateProps extends Omit<MotionProps,'children'> {
  children:string; className?:string; segmentClassName?:string; delay?:number; duration?:number;
  variants?:Variants; as?:MotionElementType; by?:AnimationType; startOnView?:boolean; once?:boolean;
  animation?:AnimationVariant; accessible?:boolean;
}
const staggerTimings:Record<AnimationType,number>={text:.06,word:.05,character:.03,line:.06};
const defaultContainerVariants:Variants={hidden:{opacity:1},show:{opacity:1,transition:{delayChildren:0,staggerChildren:.05}},exit:{opacity:0,transition:{staggerChildren:.05,staggerDirection:-1}}};
const hiddenStates:Record<AnimationVariant,Record<string,number|string>>={
  fadeIn:{opacity:0,y:20},blurIn:{opacity:0,filter:'blur(10px)'},blurInUp:{opacity:0,filter:'blur(10px)',y:20},blurInDown:{opacity:0,filter:'blur(10px)',y:-20},
  slideUp:{opacity:0,y:20},slideDown:{opacity:0,y:-20},slideLeft:{opacity:0,x:20},slideRight:{opacity:0,x:-20},scaleUp:{opacity:0,scale:.5},scaleDown:{opacity:0,scale:1.5}
};
const defaultItemAnimationVariants=Object.fromEntries(Object.entries(hiddenStates).map(([name,hidden])=>[name,{container:defaultContainerVariants,item:{hidden,show:{opacity:1,x:0,y:0,scale:1,filter:'blur(0px)',transition:{duration:.3}},exit:{...hidden,transition:{duration:.3}}}}])) as unknown as Record<AnimationVariant,{container:Variants;item:Variants}>;
const TextAnimateBase=({children,delay=0,duration=.3,variants,className,segmentClassName,as:Component='p',startOnView=true,once=false,by='word',animation='fadeIn',accessible=true,...props}:TextAnimateProps)=>{
  const MotionComponent=motionElements[Component];
  const reduced=useReducedMotion();
  const segments=by==='word'?children.split(/(\s+)/):by==='character'?children.split(''):by==='line'?children.split('\n'):[children];
  const timing=duration/Math.max(segments.length,1);
  const item=variants??defaultItemAnimationVariants[animation].item;
  const container:Variants={hidden:{opacity:variants?0:1},show:{opacity:1,transition:{opacity:{duration:.01,delay},delayChildren:delay,staggerChildren:timing}},exit:{opacity:0,transition:{staggerChildren:timing,staggerDirection:-1}}};
  return <AnimatePresence mode="popLayout"><MotionComponent variants={container} initial={reduced?false:'hidden'} whileInView={startOnView?'show':undefined} animate={startOnView?undefined:'show'} exit="exit" className={cn('whitespace-pre-wrap',className)} viewport={{once}} aria-label={accessible?children:undefined} {...props}>
    {accessible&&<span className="sr-only">{children}</span>}{segments.map((segment,i)=><motion.span key={`${by}-${segment}-${i}`} variants={reduced?{hidden:{opacity:1},show:{opacity:1}}:item} custom={i*staggerTimings[by]} className={cn(by==='line'?'block':'inline-block whitespace-pre',segmentClassName)} aria-hidden={accessible?true:undefined}>{segment}</motion.span>)}
  </MotionComponent></AnimatePresence>;
};
export const TextAnimate=memo(TextAnimateBase);
