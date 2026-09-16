import React, {useEffect, useState} from 'react';
import {AbsoluteFill, Audio, cancelRender, continueRender, delayRender, Easing,
  interpolate, Sequence, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';

const ink = '#111316';
const paper = '#efeeeb';
const sans = 'Film Inter';
const serif = 'Film Caslon';
const clamp = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;
const ease = Easing.bezier(0.22, 1, 0.36, 1);
const ramp = (t: number, start: number, duration = 1) => interpolate(t, [start, start + duration], [0, 1], {...clamp, easing: ease});
const fade = (t: number, duration: number) => Math.min(ramp(t, 0, 0.9), 1 - ramp(t, duration - 0.65, 0.65));
const useSeconds = () => useCurrentFrame() / useVideoConfig().fps;

const Fonts: React.FC = () => {
  const [handle] = useState(() => delayRender('Loading local brand typography'));
  useEffect(() => {
    Promise.all([
      new FontFace(sans, `url(${staticFile('fonts/inter.woff2')})`, {weight: '100 900'}).load(),
      new FontFace(serif, `url(${staticFile('fonts/caslon.ttf')})`).load(),
    ]).then(fonts => {
      const fontSet = document.fonts as FontFaceSet & {add(font: FontFace): FontFaceSet};
      fonts.forEach(font => fontSet.add(font));
      continueRender(handle);
    })
      .catch(cancelRender);
  }, [handle]);
  return null;
};

const Grain = () => <AbsoluteFill style={{pointerEvents: 'none', opacity: 0.055, mixBlendMode: 'screen'}}>
  <svg width="100%" height="100%"><filter id="grain"><feTurbulence type="fractalNoise" baseFrequency="0.74" numOctaves="3" stitchTiles="stitch"/></filter><rect width="100%" height="100%" filter="url(#grain)" opacity="0.7"/></svg>
</AbsoluteFill>;

const Label: React.FC<{children: React.ReactNode; style?: React.CSSProperties}> = ({children, style}) =>
  <div style={{fontFamily: sans, textTransform: 'uppercase', fontSize: 17, letterSpacing: 4, fontWeight: 400, ...style}}>{children}</div>;

const Reveal: React.FC<{children: React.ReactNode; at?: number; style?: React.CSSProperties}> = ({children, at = 0, style}) => {
  const t = useSeconds();
  const p = ramp(t, at, 1.3);
  return <div style={{opacity: p, transform: `translateY(${(1-p)*28}px)`, filter: `blur(${(1-p)*5}px)`, ...style}}>{children}</div>;
};

const Wordmark: React.FC<{width?: number; dark?: boolean; metal?: boolean}> = ({width = 960, dark = false, metal = false}) => {
  const t = useSeconds();
  return <div style={{position: 'relative', width, height: width * 109 / 813.113}}>
    <div style={{width: '100%', height: '100%', maskImage: `url(${staticFile('wordmark.svg')})`, maskSize: 'contain', maskRepeat: 'no-repeat',
      background: metal ? `linear-gradient(106deg, #eef0f2 ${-30+t*9}%, #747b84 ${-9+t*9}%, #f2f0ed ${12+t*9}%, #7f8791 ${30+t*9}%, #e5e5e2 ${53+t*9}%)` : dark ? ink : paper}}/>
    <div style={{position: 'absolute', right: -13, top: 1, fontFamily: serif, fontSize: width*0.026, color: dark ? ink : '#b5bac0'}}>1</div>
  </div>;
};

const MetalCard: React.FC<{width?: number; height?: number; logo?: boolean}> = ({width = 1150, height = 610, logo = true}) => {
  const t = useSeconds();
  const sweep = 17 + Math.sin(t*0.31)*23;
  return <div style={{width, height, position: 'relative', overflow: 'hidden', borderRadius: 34,
    background: '#080d15', border: '1px solid #ffffff15', boxShadow: '0 70px 160px #00000080',
    transform: `perspective(2000px) rotateY(${Math.sin(t*0.19)*2.5}deg) rotateX(${Math.cos(t*0.2)*1.6}deg)`}}>
    <AbsoluteFill style={{background: `linear-gradient(112deg, #737a80 -20%, #92969a ${sweep-31}%, #121922 ${sweep+5}%, #050a12 ${sweep+23}%, #676e77 ${sweep+75}%, #252c35 120%)`}}/>
    <AbsoluteFill style={{background: `radial-gradient(ellipse at ${70+t*1.2}% 15%, #c9cdd328, transparent 61%), linear-gradient(112deg, transparent 25%, #d7dce009 43%, transparent 60%)`}}/>
    <Grain/>
    <AbsoluteFill style={{alignItems: 'center', justifyContent: 'center'}}>{logo && <Wordmark width={width*0.76} metal/>}</AbsoluteFill>
  </div>;
};

const Opening = () => {
  const t = useSeconds();
  return <AbsoluteFill style={{opacity: fade(t, 6), alignItems: 'center', justifyContent: 'center'}}>
    <div style={{position: 'absolute', top: 92, left: 112}}><Label style={{color: '#878b91'}}>Leviathanvestry</Label></div>
    <div style={{position: 'absolute', width: 1500, height: 600, top: 850-t*8, borderRadius: '50%', borderTop: '1px solid #aeb7c255', boxShadow: '0 -30px 120px #b8c7de0b', transform: 'rotate(-12deg)'}}/>
    <Reveal at={0.35} style={{textAlign: 'center'}}>
      <div style={{fontSize: 118, fontFamily: serif, letterSpacing: -6}}>Life moves.</div>
      <Reveal at={1.8} style={{fontSize: 29, marginTop: 34, color: '#a7aaaf', fontWeight: 350}}>In a thousand different directions.</Reveal>
    </Reveal>
  </AbsoluteFill>;
};

const Clarity = () => {
  const t = useSeconds();
  const gather = ramp(t, 2.1, 2.2);
  const items = [{label: 'Accounts', x: 220, y: 220}, {label: 'Plans', x: 1380, y: 200},
    {label: 'Everyday life', x: 190, y: 730}, {label: 'Commitments', x: 1450, y: 730},
    {label: 'Possibilities', x: 880, y: 150}];
  return <AbsoluteFill style={{opacity: fade(t, 6)}}>
    {items.map((item, i) => <div key={item.label} style={{position: 'absolute', left: item.x+(960-item.x)*gather, top: item.y+(540-item.y)*gather,
      opacity: (1-ramp(t,2.1,0.5))*ramp(t, i*0.1, 1)*0.45, transform: 'translate(-50%, -50%)', color: '#a7b1bc', fontSize: 22}}>{item.label}</div>)}
    <AbsoluteFill style={{alignItems: 'center', justifyContent: 'center'}}>
      <Reveal at={0.4} style={{fontSize: 88, textAlign: 'center', letterSpacing: -4, lineHeight: 1.2, fontWeight: 350}}>Your money.<br/><span style={{fontFamily: serif}}>One clear picture.</span></Reveal>
      <div style={{marginTop: 75, width: 720*ramp(t, 2.2, 2.4), height: 1, background: 'linear-gradient(90deg, transparent, #c4cbd1, transparent)'}}/>
    </AbsoluteFill>
  </AbsoluteFill>;
};

const Introduction = () => {
  const t = useSeconds();
  const p = ramp(t, 0, 2.3);
  return <AbsoluteFill style={{opacity: fade(t, 8), justifyContent: 'center', alignItems: 'center'}}>
    <Reveal at={0.6} style={{position: 'absolute', top: 96}}><Label style={{color: '#9da3ad'}}>Introducing</Label></Reveal>
    <div style={{transform: `scale(${0.92+p*0.08}) translateY(${(1-p)*45}px)`, opacity: p}}><MetalCard/></div>
    <Reveal at={2.2} style={{position: 'absolute', bottom: 98, fontSize: 27, color: '#b8bbc0', letterSpacing: 0.1}}>Financial intelligence. For the life you want.</Reveal>
  </AbsoluteFill>;
};

const Overview = () => {
  const t = useSeconds();
  const p = ramp(t, 1.4, 2.2);
  return <AbsoluteFill style={{color: ink, opacity: fade(t, 6)}}>
    <div style={{position: 'absolute', left: 116, top: 118}}>
      <Reveal><Label style={{color: '#737775'}}>Understand</Label></Reveal>
      <Reveal at={0.2} style={{fontFamily: serif, fontSize: 91, letterSpacing: -5, lineHeight: 1.14, marginTop: 50}}>Everything.<br/>In perspective.</Reveal>
      <Reveal at={1} style={{fontSize: 24, lineHeight: 1.6, color: '#777a77', marginTop: 34}}>Accounts, commitments and goals.<br/>A connected view of your financial life.</Reveal>
    </div>
    <div style={{position: 'absolute', left: 880, right: 120, top: 205, height: 615, opacity: ramp(t, 0.7), transform: `translateY(${(1-ramp(t,0.7))*35}px)`}}>
      <Label style={{color: '#686e6b', fontSize: 15}}>Your financial picture</Label>
      <div style={{height: 260, position: 'relative', marginTop: 46}}>
        <svg width="790" height="260" viewBox="0 0 790 260">
          <defs><linearGradient id="area" x1="0" y1="0" x2="0" y2="1"><stop stopColor="#82928b" stopOpacity="0.15"/><stop offset="1" stopColor="#82928b" stopOpacity="0"/></linearGradient><clipPath id="chart-reveal"><rect width={790*p} height="260"/></clipPath></defs>
          {[60, 140, 220].map(y=><line key={y} x1="0" x2="790" y1={y} y2={y} stroke="#d9dbd7"/>)}
          <g clipPath="url(#chart-reveal)"><path d="M0 202 C90 205 110 164 180 176 S300 140 355 150 S460 92 520 111 S630 62 685 68 S755 37 790 42 L790 260 L0 260Z" fill="url(#area)"/>
          <path d="M0 202 C90 205 110 164 180 176 S300 140 355 150 S460 92 520 111 S630 62 685 68 S755 37 790 42" fill="none" stroke="#596e62" strokeWidth="3"/></g>
        </svg>
      </div>
      {['Accounts', 'Upcoming commitments', 'Long-term goals'].map((label, i)=><Reveal key={label} at={1+i*0.35} style={{display:'flex', alignItems:'center', justifyContent:'space-between', padding:'21px 0', borderBottom:'1px solid #d5d7d2', fontSize:23}}><span>{label}</span><span style={{color:'#777e76', fontSize:20}}>Connected <span style={{marginLeft:24}}>↗</span></span></Reveal>)}
    </div>
    <div style={{position:'absolute', bottom:55, right:120, fontSize:14, color:'#8a8d87'}}>Illustrative product visualization</div>
  </AbsoluteFill>;
};

const Decision = () => {
  const t = useSeconds();
  const answer = ramp(t, 3.1, 1.25);
  return <AbsoluteFill style={{color:ink, opacity:fade(t,10), alignItems:'center'}}>
    <Reveal at={0.1} style={{position:'absolute', top:90}}><Label style={{color:'#777d77'}}>Explore what comes next</Label></Reveal>
    <div style={{position:'absolute', top:235-answer*70, width:1390, textAlign:'center'}}>
      <Reveal at={0.35} style={{fontFamily:serif, fontSize:77, letterSpacing:-3, lineHeight:1.2}}>“Can I take a month off?”</Reveal>
      <Reveal at={1.4} style={{fontSize:24, color:'#81867f', marginTop:30, opacity:1-answer}}>A life question. With a financial answer.</Reveal>
    </div>
    <div style={{position:'absolute', top:385, left:270, right:270, opacity:answer, transform:`translateY(${(1-answer)*45}px)`}}>
      <div style={{display:'flex', alignItems:'center', gap:18, fontSize:18, color:'#798076',letterSpacing:3}}><span style={{height:8,width:8,borderRadius:8,background:'#697e6c'}}/>VESTRY<span style={{height:1, background:'#d2d5ce', flex:1}}/></div>
      <div style={{fontSize:42, letterSpacing:-1.5, marginTop:32}}>Let’s see what that would mean.</div>
      <div style={{display:'flex', gap:60, marginTop:50}}>
        {['Cover the essentials.', 'Protect your commitments.', 'Keep your goals in view.'].map((line,i)=><Reveal key={line} at={3.7+i*.55} style={{flex:1, borderTop:'1px solid #bfc6ba', paddingTop:27, fontSize:24, lineHeight:1.5}}><div style={{fontSize:14,color:'#91958d',marginBottom:20}}>0{i+1}</div>{line}</Reveal>)}
      </div>
      <Reveal at={6.3} style={{marginTop:65, borderTop:'1px solid #d3d6ce', paddingTop:30, display:'flex', justifyContent:'space-between', alignItems:'center'}}>
        <span style={{fontSize:22,color:'#6e756b'}}>Compare the possibilities. Choose your next step.</span>
        <div style={{padding:'18px 28px',border:'1px solid #aeb7a7',borderRadius:40,fontSize:19}}>Explore scenarios <span style={{marginLeft:23}}>↗</span></div>
      </Reveal>
    </div>
    <div style={{position:'absolute',bottom:55,right:120,fontSize:14,color:'#8a8d87'}}>Illustrative product visualization</div>
  </AbsoluteFill>;
};

const Trust = () => {
  const t=useSeconds();
  return <AbsoluteFill style={{opacity:fade(t,7),alignItems:'center',justifyContent:'center'}}>
    <Reveal style={{position:'absolute', top:118}}><Label style={{color:'#999fa5'}}>Built around your decisions</Label></Reveal>
    <div style={{width:1450,display:'flex',gap:78,marginTop:-12}}>
      {[
        ['Grounded.', 'Your ledger provides the context.'],
        ['Considered.', 'Explore the impact before you act.'],
        ['Yours.', 'You approve the next step.'],
      ].map(([title,body],i)=><Reveal key={title} at={0.5+i*0.75} style={{flex:1}}>
        <div style={{fontSize:14,color:'#767e87',letterSpacing:3,marginBottom:45}}>0{i+1}</div>
        <div style={{height:1,background:'#aab6c033',marginBottom:48}}/>
        <div style={{fontFamily:serif,fontSize:64,letterSpacing:-3}}>{title}</div>
        <div style={{fontSize:22,color:'#979ea6',marginTop:28,lineHeight:1.65,maxWidth:340}}>{body}</div>
      </Reveal>)}
    </div>
  </AbsoluteFill>;
};

const Vision = () => {
  const t=useSeconds();
  return <AbsoluteFill style={{opacity:fade(t,6),alignItems:'center',justifyContent:'center'}}>
    <div style={{position:'absolute',left:-100,top:910-t*22,width:2300,height:1100,borderRadius:'50%',borderTop:'1px solid #b8c5cf77',transform:'rotate(-16deg)',boxShadow:'0 -65px 180px #b4c5db0c'}}/>
    <Reveal at={0.3} style={{fontSize:98,letterSpacing:-5,fontWeight:350,textAlign:'center',lineHeight:1.24}}>Less noise.<br/><span style={{fontFamily:serif}}>More possibility.</span></Reveal>
  </AbsoluteFill>;
};

const End = () => {
  const t=useSeconds();
  return <AbsoluteFill style={{opacity:Math.min(ramp(t,0,1.5),1-interpolate(t,[6.2,7],[0,1],clamp)),alignItems:'center',justifyContent:'center'}}>
    <div style={{transform:`scale(${0.97+ramp(t,0,5)*0.03}) translateY(-40px)`}}><MetalCard width={1150} height={565}/></div>
    <Reveal at={1.1} style={{position:'absolute',bottom:143,fontFamily:sans,fontSize:28,color:'#b8bdc4',letterSpacing:0.15}}>Make room for what matters.</Reveal>
  </AbsoluteFill>;
};

const PaperBackground = () => {
  const t = useSeconds();
  return <AbsoluteFill style={{background:paper,opacity:Math.min(ramp(t,19.7,0.9),1-ramp(t,35.5,0.5))}}/>;
};

export const LaunchFilm = () => <AbsoluteFill style={{background:'#030507',color:paper,fontFamily:sans,fontWeight:400}}>
  <Fonts/>
  <Audio src={staticFile('soundtrack.wav')} volume={0.85}/>
  <PaperBackground/>
  <Sequence from={0} durationInFrames={180}><Opening/></Sequence>
  <Sequence from={180} durationInFrames={180}><Clarity/></Sequence>
  <Sequence from={360} durationInFrames={240}><Introduction/></Sequence>
  <Sequence from={600} durationInFrames={180}><Overview/></Sequence>
  <Sequence from={780} durationInFrames={300}><Decision/></Sequence>
  <Sequence from={1080} durationInFrames={210}><Trust/></Sequence>
  <Sequence from={1290} durationInFrames={180}><Vision/></Sequence>
  <Sequence from={1470} durationInFrames={210}><End/></Sequence>
</AbsoluteFill>;
