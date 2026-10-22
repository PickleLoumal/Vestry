'use strict';
// Node.js, built-in modules only. Run: node export-svg.cjs
const fs=require('fs'),path=require('path'),vm=require('vm'),crypto=require('crypto');
const root=__dirname,raw=fs.readFileSync(path.join(root,'source/glyphs-edition52.json'),'utf8'),data=JSON.parse(raw),html=fs.readFileSync(path.join(root,'html/Vestry-Icons-Edition52.html'),'utf8');
const embedded=JSON.parse(html.match(/<script id="glyph-data" type="application\/json">([\s\S]*?)<\/script>/)[1]);
if(JSON.stringify(embedded.glyphs)!==JSON.stringify(data.glyphs))throw Error('HTML/source mismatch');
const script=[...html.matchAll(/<script[^>]*>([\s\S]*?)<\/script>/g)][1][1].split('const MODES=')[0];
const ctx={document:{getElementById(){return{textContent:raw};}},console};vm.createContext(ctx);vm.runInContext(script+'\nthis.render=symbolSVG;',ctx);
const base=JSON.parse(fs.readFileSync(path.join(root,'source/edition52-exact-settings.json'))).rendererState;
const sha=s=>crypto.createHash('sha256').update(s).digest('hex'),entries=[];
for(const g of data.glyphs){entries.push({g,key:g.id,variant:'outline',parentId:null});for(const v of Object.keys(g.colorVariants||{}))entries.push({g,key:g.id+'--'+v,variant:v,parentId:g.id});}
if(data.glyphs.length!==234||entries.length!==236||new Set(entries.map(e=>e.key)).size!==236)throw Error('Inventory mismatch');
const manifest={edition:52,sourceSHA256:sha(raw),baseCount:234,optionalVariants:2,svgCount:0,modes:['automatic','monochrome','hierarchical','palette','multicolor'],themes:['light','dark'],weight:600,opticalSize:24,paintStyle:'gradient',background:'transparent',defaultDirectory:'svg/multicolor/light',historicalIds:['transport'],pdfBaseCount:233,pdfOptionalVariants:2,files:[]};
for(const mode of manifest.modes)for(const theme of manifest.themes)for(const e of entries){const state={...base,mode,colorScheme:theme,color:theme==='dark'?'#99958d':'#959189',colorVariant:e.variant};const svg=ctx.render(e.g,state).svg;if(svg.includes('NaN'))throw Error(e.key+' NaN');const ids=[...svg.matchAll(/\sid="([^"]+)"/g)].map(m=>m[1]);if(new Set(ids).size!==ids.length)throw Error('duplicate local ID');for(const m of svg.matchAll(/url\(#([^)]+)\)/g))if(!ids.includes(m[1]))throw Error('Broken reference');const filename=`svg/${mode}/${theme}/${e.key}.svg`;fs.mkdirSync(path.dirname(path.join(root,filename)),{recursive:true});fs.writeFileSync(path.join(root,filename),svg);manifest.files.push({path:filename,id:e.key,parentId:e.parentId,colorVariant:e.variant,label:e.g.label,displayGroup:e.g.displayGroup,historical:e.g.id==='transport',mode,theme,sha256:sha(svg)});}
manifest.svgCount=manifest.files.length;fs.writeFileSync(path.join(root,'manifest.json'),JSON.stringify(manifest,null,2)+'\n');console.log(JSON.stringify({base:234,variants:2,svgCount:manifest.svgCount,sourceSHA256:manifest.sourceSHA256},null,2));
