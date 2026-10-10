const assert = require('node:assert/strict')
const test = require('node:test')
const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const http = require('node:http')
const { spawnSync } = require('node:child_process')
const publisher = path.resolve(__dirname, '../scripts/publish-business-release.mjs')

function shellQuote(value) {
  return `'${value.replaceAll("'", "'\\''")}'`
}

async function fixture(t) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'business-publisher-'))
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }))
  const bin = path.join(dir, 'bin'); fs.mkdirSync(bin)
  const stateFile = path.join(dir, 'github.json')
  fs.writeFileSync(stateFile, JSON.stringify({ releases: [], calls: [], nextId: 1 }))
  const fakeGhScript = path.join(bin, 'gh.cjs')
  fs.writeFileSync(fakeGhScript, `
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto')
const state=JSON.parse(fs.readFileSync(process.env.FAKE_GH_STATE)),args=process.argv.slice(2)
state.calls.push(args)
function done(value,status=0){fs.writeFileSync(process.env.FAKE_GH_STATE,JSON.stringify(state));if(value!==undefined)process.stdout.write(typeof value==='string'?value:JSON.stringify(value));process.exit(status)}
if(process.env.FAKE_GH_FAIL && args[0]==='api')done('API unavailable',1)
if(args[0]==='api'){
 const endpoint=args.find(a=>a.startsWith('repos/'))
 if(endpoint.endsWith('/releases?per_page=100'))done([state.releases.map(({id,tag_name})=>({id,tag_name}))])
 const list=endpoint.match(/releases\\/(\\d+)\\/assets\\?per_page=100$/)
 if(list&&process.env.FAKE_GH_FAIL_ASSETS)done('Asset inventory unavailable',1)
 if(list)done([state.releases.find(r=>r.id===Number(list[1])).assets.map(({body,...asset})=>asset)])
 const asset=state.releases.flatMap(r=>r.assets).find(a=>endpoint.endsWith('/assets/'+a.id))
 if(asset)done(Buffer.from(asset.body,'base64').toString())
 done('Not found',1)
}
if(args[0]==='release' && args[1]==='create'){
 state.releases.push({id:state.nextId++,tag_name:args[2],assets:[]});done('created')
}
const release=state.releases.find(r=>r.tag_name===args[2])
if(!release)done('Release not found',1)
if(args[1]==='upload'){
 const name=path.basename(args[3]),old=release.assets.find(a=>a.name===name)
 if(process.env.FAKE_GH_FAIL_UPLOAD===name)done('Upload failed',1)
 if(old&&!args.includes('--clobber'))done('Asset already exists',1)
 const data=fs.readFileSync(args[3])
 if(process.env.FAKE_GH_DROP_UPLOAD===name)done('accepted but missing')
 release.assets=release.assets.filter(a=>a.name!==name)
 release.assets.push({id:state.nextId++,name,body:data.toString('base64'),digest:'sha256:'+crypto.createHash('sha256').update(data).digest('hex'),created_at:new Date().toISOString()})
 if(name.endsWith('.snapshot.json')&&process.env.FAKE_GH_NEWER_TIMESTAMP){
  const timestamp=release.assets.find(a=>a.name==='timestamp.json'),newer=fs.readFileSync(process.env.FAKE_GH_NEWER_TIMESTAMP)
  timestamp.body=newer.toString('base64');timestamp.digest='sha256:'+crypto.createHash('sha256').update(newer).digest('hex')
 }
 done('uploaded')
}
if(args[1]==='delete-asset'){release.assets=release.assets.filter(a=>a.name!==args[3]);done('deleted')}
done('Unexpected command',1)
`)
  // A shebang cannot contain the runner's Node path when the volume has spaces.
  fs.writeFileSync(path.join(bin, 'gh'), `#!/bin/sh
exec ${shellQuote(process.execPath)} ${shellQuote(fakeGhScript)} "$@"
`, { mode: 0o755 })
  const signer = await import('../scripts/business-updates.mjs')
  const keys = path.join(dir, 'keys'), root = path.join(dir, 'root.json'), output = path.join(dir, 'output')
  signer.initializeKeys(keys, root)
  signer.publishMetadata(output, root, keys, Buffer.from('synthetic package'), '0.2.99', 'a'.repeat(40), 100)
  const tag='business-beta-0.2.99'
  const state=()=>JSON.parse(fs.readFileSync(stateFile))
  const write=value=>fs.writeFileSync(stateFile,JSON.stringify(value))
  const run=(extra={},command='publish',value=output)=>spawnSync(process.execPath,[publisher,command,'example/releases',tag,value],{encoding:'utf8',env:{...process.env,PATH:bin,FAKE_GH_STATE:stateFile,...extra}})
  const success=()=>{const result=run();assert.equal(result.status,0,result.stderr);return state()}
  return {dir,bin,keys,root,output,signer,tag,state,write,run,success}
}

test('first publication works with only gh on PATH and uploads timestamp last', async t => {
 const f=await fixture(t),s=f.success()
 const uploads=s.calls.filter(a=>a[0]==='release'&&a[1]==='upload')
 assert.equal(uploads.length,5)
 assert.equal(path.basename(uploads.at(-1)[3]),'timestamp.json')
 assert.ok(uploads.at(-1).includes('--clobber'))
 assert.ok(uploads.slice(0,-1).every(a=>!a.includes('--clobber')))
})
test('existing assets and an identical repeat cause no uploads or create', async t => {
 const f=await fixture(t); f.success()
 const before=f.state().calls.length;f.success()
 assert.ok(f.state().calls.slice(before).every(a=>a[0]==='api'))
 const exists=f.run({},'exists','timestamp.json');assert.equal(exists.status,0);assert.equal(exists.stdout.trim(),'true')
})
test('missing gh and failed API inventory cannot be interpreted as absence', async t => {
 const f=await fixture(t)
 for(const env of [{PATH:path.join(f.dir,'missing')},{FAKE_GH_FAIL:'1'}])assert.notEqual(f.run(env).status,0)
 assert.equal(f.state().releases.length,0)
 assert.ok(f.state().calls.every(a=>a[0]==='api'))
 assert.notEqual(f.run({FAKE_GH_FAIL:'1'},'exists','timestamp.json').status,0)
 const absent=f.run({},'exists','timestamp.json');assert.equal(absent.status,0);assert.equal(absent.stdout.trim(),'false')
 f.success();const before=f.state().calls.length
 assert.notEqual(f.run({FAKE_GH_FAIL_ASSETS:'1'}).status,0)
 assert.notEqual(f.run({FAKE_GH_FAIL_ASSETS:'1'},'exists','timestamp.json').status,0)
 assert.ok(f.state().calls.slice(before).every(a=>a[0]==='api'))
})
test('an existing same-name different immutable asset aborts before mutations', async t => {
 const f=await fixture(t);f.success();const before=f.state().calls.length
 fs.appendFileSync(path.join(f.output,'100.snapshot.json'),'changed')
 const result=f.run();assert.notEqual(result.status,0);assert.match(result.stderr,/Immutable asset differs/)
 assert.ok(f.state().calls.slice(before).every(a=>a[0]==='api'))
})
test('upload failure or missing readback never publishes timestamp', async t => {
 for (const failure of ['FAKE_GH_FAIL_UPLOAD','FAKE_GH_DROP_UPLOAD']) {
  const f=await fixture(t)
  assert.notEqual(f.run({[failure]:'100.snapshot.json'}).status,0)
  assert.ok(!f.state().calls.some(a=>a[1]==='upload'&&path.basename(a[3])==='timestamp.json'))
  f.success() // Retry completes the partial release without replacing its immutable files.
 }
})
test('older or modified same-version timestamps are rejected', async t => {
 const f=await fixture(t);f.success();const before=f.state().calls.length
 const file=path.join(f.output,'timestamp.json'),original=fs.readFileSync(file)
 for(const version of [99,100]){
  const value=JSON.parse(original);value.signed.version=version;value.signed.expires='2099-01-01T00:00:00Z'
  fs.writeFileSync(file,JSON.stringify(value));assert.notEqual(f.run().status,0)
 }
 assert.ok(f.state().calls.slice(before).every(a=>a[0]==='api'))
})
test('a newer timestamp appearing during immutable upload is not overwritten', async t => {
 const f=await fixture(t);f.success()
 const next=path.join(f.dir,'next'),newer=path.join(f.dir,'newer')
 for(const [output,version] of [[next,101],[newer,102]])f.signer.publishMetadata(output,f.root,f.keys,Buffer.from('synthetic package'),'0.2.99','a'.repeat(40),version)
 const before=f.state().calls.length,result=f.run({FAKE_GH_NEWER_TIMESTAMP:path.join(newer,'timestamp.json')},'publish',next)
 assert.notEqual(result.status,0);assert.match(result.stderr,/Timestamp version must increase/)
 assert.ok(!f.state().calls.slice(before).some(a=>a[1]==='upload'&&path.basename(a[3])==='timestamp.json'))
 const published=f.state().releases[0].assets.find(a=>a.name==='timestamp.json')
 assert.equal(JSON.parse(Buffer.from(published.body,'base64')).signed.version,102)
})
test('scheduled refresh needs no targets key, preserves targets, increases versions, and prunes only old snapshots', async t => {
 const f=await fixture(t);f.success()
 fs.unlinkSync(path.join(f.keys,'targets.pem'))
 const server=http.createServer((req,res)=>{
  const name=decodeURIComponent(req.url.slice(1)),asset=f.state().releases[0].assets.find(a=>a.name===name)
  res.statusCode=asset?200:404;res.end(asset?Buffer.from(asset.body,'base64'):undefined)
 })
 await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));t.after(()=>server.close())
 const url=`http://127.0.0.1:${server.address().port}/`,fresh=path.join(f.dir,'fresh')
 await f.signer.refreshFreshness(url,fresh,f.root,f.keys,101)
 assert.deepEqual(fs.readdirSync(fresh).sort(),['101.snapshot.json','timestamp.json'])
 assert.equal(JSON.parse(fs.readFileSync(path.join(fresh,'101.snapshot.json'))).signed.meta['targets.json'].version,100)
 const state=f.state();state.releases[0].assets.find(a=>a.name==='100.snapshot.json').created_at='2020-01-01T00:00:00Z';f.write(state)
 const before=f.state().calls.length,result=f.run({},'publish',fresh);assert.equal(result.status,0,result.stderr)
 const actions=f.state().calls.slice(before).filter(a=>a[0]==='release')
 assert.deepEqual(actions.map(a=>[a[1],a[1]==='upload'?path.basename(a[3]):a[3]]),[['upload','101.snapshot.json'],['upload','timestamp.json'],['delete-asset','100.snapshot.json']])
 assert.ok(f.state().releases[0].assets.some(a=>a.name==='100.targets.json'))
 const repeatedAt=f.state().calls.length,repeated=f.run({},'publish',fresh)
 assert.equal(repeated.status,0,repeated.stderr)
 assert.ok(f.state().calls.slice(repeatedAt).every(a=>a[0]==='api'))
 await assert.rejects(f.signer.refreshFreshness(url,path.join(f.dir,'rollback'),f.root,f.keys,101),/version must increase/)
})
