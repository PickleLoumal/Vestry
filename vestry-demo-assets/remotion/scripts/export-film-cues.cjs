const fs=require('node:fs'),path=require('node:path'),ts=require('typescript');
const root=path.resolve(__dirname,'..');
const source=ts.createSourceFile('film.tsx',fs.readFileSync(path.join(root,'src/compositions/IntroducingVestry.tsx'),'utf8'),ts.ScriptTarget.Latest,true,ts.ScriptKind.TSX);
const mod={exports:{}};
const compiled=ts.transpileModule(fs.readFileSync(path.join(root,'src/compositions/introducingMotion.ts'),'utf8'),{compilerOptions:{module:ts.ModuleKind.CommonJS}}).outputText;
new Function('exports','module',compiled)(mod.exports,mod);
const {revealCount,titleSchedule,reasoningLabels,reasoningDuration}=mod.exports;
const shots=[];let array;
function visit(n){if(ts.isVariableDeclaration(n)&&n.name.getText(source)==='filmShots')array=n.initializer;ts.forEachChild(n,visit)}visit(source);
function literal(n){if(!n)return true;if(ts.isJsxExpression(n)||ts.isParenthesizedExpression(n))return literal(n.expression);if(ts.isStringLiteral(n)||ts.isNumericLiteral(n))return ts.isNumericLiteral(n)?Number(n.text):n.text;return undefined;}
for(const item of array.elements){const props=Object.fromEntries(item.properties.map(p=>[p.name.getText(source),p.initializer]));let node=props.node;while(ts.isParenthesizedExpression(node))node=node.expression;const jsx=ts.isJsxElement(node)?node.openingElement:node;const p=Object.fromEntries(jsx.attributes.properties.map(a=>[a.name.getText(source),literal(a.initializer)]));shots.push({frame:literal(props.frame),end:literal(props.end),label:literal(props.label),component:jsx.tagName.getText(source),props:p});}
const cues=[];
for(const shot of shots){
 const {frame,end,component,props}=shot;
 if(component==='Conversation'){
  shot.processing={frame:frame+props.inputFrames+24,end:frame+props.inputFrames+24+reasoningDuration(props.kind),labels:reasoningLabels[props.kind]};
  shot.outputFrame=frame+props.inputFrames+reasoningDuration(props.kind)+50;
  const txt=props.prompt,duration=props.inputFrames;
  const ink=JSON.parse(fs.readFileSync(path.join(root,'research/composer-ink-track.json'))).progress;
  const count=f=>{const x=Math.max(0,Math.min(95,f/(duration-1)*95)),a=Math.floor(x),b=Math.min(95,a+1);return Math.floor(txt.length*(ink[a]+(ink[b]-ink[a])*(x-a)))};
  for(let f=0;f<duration;f++){const now=count(f),prev=count(f-1);if(now>prev&&txt.slice(prev,now).trim())cues.push(frame+f);}
  if(count(duration-1)!==txt.length)throw Error('Prompt incomplete before send');
 }
 if(component==='Title'){
  const {prefix,births}=titleSchedule(props.text,props.introduction??false);
  births.forEach((f,i)=>{if(props.text[prefix.length+i]?.trim()&&frame+f<end)cues.push(frame+f)});
 }
}
// Native follow-up uses the same reveal schedule as its ChatInput.
for(let f=188;f<229;f++){const txt='What changes if I take three months off?';const n=revealCount(txt.length,f-188,3.6,txt.length/43*30),p=revealCount(txt.length,f-189,3.6,txt.length/43*30);if(n>p&&txt.slice(p,n).trim())cues.push(shots.find(s=>s.component==='Answer').frame+f);}
for(let i=0;i<shots.length;i++){if(shots[i].frame!==(i?shots[i-1].end:0))throw Error('Timeline gap / overlap');if(shots[i].end<=shots[i].frame)throw Error('Empty shot')}
const durationFrames=shots.at(-1).end;
fs.writeFileSync(path.join(root,'public/introducing-vestry/film-schedule.json'),JSON.stringify({fps:30,durationFrames,shots,typingFrames:[...new Set(cues)].sort((a,b)=>a-b)},null,2));
console.log(`${shots.length} contiguous shots; ${new Set(cues).size} shared typing cues`);
