const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),os=require('node:os'),path=require('node:path'),http=require('node:http');
const { SentryEventPolicy } = require('./source-module.cjs')('../../packages/telemetry/sentry-event-policy')
const {startRendererServer}=require('./source-module.cjs')('renderer-server');
const {SidecarManager,findAvailableLoopbackPort}=require('./source-module.cjs')('sidecar');
const WebSocket=require(require.resolve('ws',{paths:[path.resolve(__dirname,'../../frontend/node_modules')]}));
const token='a'.repeat(43),cookie='vestry_desktop_startup='+token;
test('a reset downstream WebSocket closes its upstream without throwing in the host', {timeout:5000}, async t=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'vestry-ws-reset-')),socketPath=path.join(dir,'api.sock'),port=await findAvailableLoopbackPort();
 fs.writeFileSync(path.join(dir,'index.html'),'host remains available');
 const backend=http.createServer();
 const wss=new WebSocket.Server({server:backend});
 await new Promise(r=>backend.listen(socketPath,r));
 const host=await startRendererServer({port,socketPath,staticRoot:dir,startupToken:token});
 t.after(async()=>{await host.close();wss.close();await new Promise(r=>backend.close(r));fs.rmSync(dir,{recursive:true,force:true})});
 const base=`http://127.0.0.1:${port}`;
 for(let i=0;i<3;i++){
  const upstreamClosed=new Promise(resolve=>wss.once('connection',peer=>peer.once('close',resolve)));
  const ws=new WebSocket(base.replace('http:','ws:')+'/agents/ws','vestry.v2',{headers:{cookie}});
  await new Promise((resolve,reject)=>{ws.once('open',resolve);ws.once('error',reject)});
  ws._socket.resetAndDestroy();
  await upstreamClosed;
  assert.equal(await(await fetch(base+'/',{headers:{cookie}})).text(),'host remains available');
 }
});
test('an interrupted upstream response closes the client request and leaves the host available',async t=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'vestry-response-reset-')),socketPath=path.join(dir,'api.sock'),port=await findAvailableLoopbackPort();
 fs.writeFileSync(path.join(dir,'index.html'),'<html>host still available</html>');
 const backend=http.createServer((_req,res)=>{
  res.writeHead(200,{'content-type':'text/plain','content-length':'100'});
  res.write('partial');
  setTimeout(()=>res.destroy(),20);
 });
 await new Promise(r=>backend.listen(socketPath,r));
 const host=await startRendererServer({port,socketPath,staticRoot:dir,startupToken:token});
 t.after(async()=>{await host.close();await new Promise(r=>backend.close(r));fs.rmSync(dir,{recursive:true,force:true})});
 const base=`http://127.0.0.1:${port}`;
 const response=await fetch(base+'/api/interrupted',{headers:{cookie},signal:AbortSignal.timeout(1000)});
 assert.equal(response.status,200);
 await assert.rejects(response.text(),error=>error.name!=='AbortError'&&error.name!=='TimeoutError');
 assert.match(await(await fetch(base+'/',{headers:{cookie}})).text(),/host still available/);
});
test('static resources are available before Python; native proxy preserves API and streaming contracts',async t=>{
 const dir=fs.mkdtempSync(path.join(os.tmpdir(),'vestry-host-')),socketPath=path.join(dir,'api.sock'),port=await findAvailableLoopbackPort();
 fs.writeFileSync(path.join(dir,'index.html'),'<html>unchanged SPA</html>');fs.writeFileSync(path.join(dir,'asset.txt'),'0123456789');
 const outside=dir+'-outside.txt';fs.writeFileSync(outside,'private');fs.symlinkSync(outside,path.join(dir,'outside.txt'));fs.symlinkSync(path.join(dir,'asset.txt'),path.join(dir,'inside.txt'));
 t.after(()=>fs.rmSync(outside,{force:true}));
 const host=await startRendererServer({port,socketPath,staticRoot:dir,startupToken:token});
 const base=`http://127.0.0.1:${port}`;let backend;
 t.after(async()=>{await host.close();if(backend)await new Promise(r=>backend.close(r));fs.rmSync(dir,{recursive:true,force:true})});
 const get=(p,opts={})=>fetch(base+p,{...opts,headers:{cookie,...opts.headers}});
 assert.match(await(await get('/')).text(),/unchanged SPA/);
 assert.equal((await get('/outside.txt')).status,404);assert.equal(await(await get('/inside.txt')).text(),'0123456789');
 assert.match(await(await get('/chat',{headers:{accept:'text/html'}})).text(),/unchanged SPA/);
 assert.equal((await get('/auth/me')).status,503);
 assert.equal((await fetch(base+'/asset.txt')).status,503);
 assert.equal((await get('/asset.txt',{headers:{cookie:'vestry_desktop_startup='+encodeURIComponent('界'.repeat(43))}})).status,503);
 assert.equal(await(await get('/asset.txt',{headers:{Range:'bytes=2-5'}})).text(),'2345');
 assert.equal(await(await get('/asset.txt',{headers:{Range:'bytes=-3'}})).text(),'789');
 assert.equal((await get('/asset.txt',{headers:{Range:'bytes=99-100'}})).status,416);
 const head=await get('/asset.txt',{method:'HEAD'});assert.equal(head.headers.get('content-length'),'10');assert.equal(await head.text(),'');
 backend=http.createServer((req,res)=>{
  if(req.url==='/ready'){res.setHeader('content-type','application/json');res.end(JSON.stringify({status:'ready',vestry_sidecar:true,desktop_sidecar_protocol:3}));return}
  if(req.url==='/redirect'){res.writeHead(302,{Location:'/auth/me','Set-Cookie':'vestry_session=opaque; HttpOnly; SameSite=Strict; Path=/'});res.end();return}
  if(req.url==='/stream'){res.writeHead(200,{'content-type':'text/event-stream'});res.write('data: first\n\n');setTimeout(()=>res.end('data: last\n\n'),100);return}
  let data='';req.on('data',b=>data+=b);req.on('end',()=>{res.setHeader('content-type','application/json');res.end(JSON.stringify({path:req.url,method:req.method,body:data,cookie:req.headers.cookie,origin:req.headers.origin}))})
 });
 const wss=new WebSocket.Server({server:backend});wss.on('connection',ws=>ws.on('message',b=>ws.send(b)));
 let upstreamConnections=0;backend.on('connection',()=>{upstreamConnections++});
 await new Promise(r=>backend.listen(socketPath,r));
 for(let i=0;i<8;i++){const response=await get('/reuse');assert.equal(response.headers.get('connection'),'keep-alive');await response.text()}
 assert.ok(upstreamConnections<=2,`Proxy reopened ${upstreamConnections} connections for 8 sequential reads`);
 const post=await(await get('/auth/session',{method:'POST',headers:{Origin:base,'content-type':'application/json'},body:'{"sample":1}'})).json();
 assert.deepEqual(post,{path:'/auth/session',method:'POST',body:'{"sample":1}',cookie,origin:base});
 assert.equal((await(await get('/accounts/42',{method:'DELETE'})).json()).method,'DELETE');
 const redirect=await get('/redirect',{redirect:'manual'});assert.equal(redirect.status,302);assert.equal(redirect.headers.get('location'),'/auth/me');assert.match(redirect.headers.get('set-cookie'),/HttpOnly; SameSite=Strict/);
 const stream=await get('/stream');const reader=stream.body.getReader();assert.equal(new TextDecoder().decode((await reader.read()).value),'data: first\n\n');await reader.cancel();
 const ws=new WebSocket(base.replace('http:','ws:')+'/agents/ws','vestry.v2',{headers:{cookie}});
 await new Promise((resolve,reject)=>{ws.on('error',reject);ws.on('open',()=>ws.send('echo'));ws.on('message',b=>{assert.equal(String(b),'echo');ws.close();resolve()})});
 const manager=new SidecarManager({python:'unused',backendRoot:dir,staticDir:dir,pgBinDir:null,appConfigFile:''},dir,{onStateChange(){},onLog(){}},path.join(dir,'backend.log'),port,true,socketPath);
 assert.equal(await manager.tryAttach(port),true);assert.equal(manager.getStatus().apiPort,port);assert.equal(manager.isProcessOwner(),false);
 wss.close();
});

test('one unavailable backend produces one original host failure across concurrent API paths', async t => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'vestry-host-outage-'))
  const socketPath = path.join(dir, 'api.sock')
  const port = await findAvailableLoopbackPort()
  fs.writeFileSync(path.join(dir, 'index.html'), 'Renderer')
  const reports = []
  const policy = new SentryEventPolicy()
  let recoveries = 0
  const host = await startRendererServer({
    port, socketPath, staticRoot: dir, startupToken: token,
    reportUnavailable(error) {
      const event = { event_id: String(reports.length + 1), tags: { error_code: 'desktop_backend_proxy' } }
      if (policy.beforeSend(event, { originalException: error })) reports.push(error)
    },
    onAvailable() { recoveries++; policy.recovered('desktop_backend_proxy') },
  })
  const base = `http://127.0.0.1:${port}`
  const backend = http.createServer((_req, res) => res.end('ready'))
  t.after(async () => {
    await host.close()
    if (backend.listening) await new Promise(resolve => backend.close(resolve))
    fs.rmSync(dir, { recursive: true, force: true })
  })
  await Promise.all(Array.from({ length: 100 }, async (_, index) => {
    const response = await fetch(`${base}/api/${index}`, { headers: { cookie } })
    assert.equal(response.status, 503)
    assert.equal(response.headers.get('x-vestry-backend-unavailable'), '1')
    assert.deepEqual(await response.json(), { detail: 'Backend is unavailable' })
  }))
  assert.equal(reports.length, 1)
  assert.equal(reports[0].code, 'ENOENT')
  assert.equal(recoveries, 0)
  // A full outbox discards the attempted sample. The backend is still down.
  policy.discarded({ event_id: '1' })
  assert.equal((await fetch(base + '/api/retry', { headers: { cookie } })).status, 503)
  assert.equal(reports.length, 2)
  policy.queued({ event_id: '2' })
  assert.equal((await fetch(base + '/api/duplicate', { headers: { cookie } })).status, 503)
  assert.equal(reports.length, 2)
  await new Promise(resolve => backend.listen(socketPath, resolve))
  assert.equal(await (await fetch(base + '/api/ready', { headers: { cookie } })).text(), 'ready')
  assert.equal(await (await fetch(base + '/api/another', { headers: { cookie } })).text(), 'ready')
  assert.equal(recoveries, 1)
  backend.closeAllConnections()
  await new Promise(resolve => backend.close(resolve))
  assert.equal((await fetch(base + '/api/ready', { headers: { cookie } })).status, 503)
  assert.equal(reports.length, 3)
})
