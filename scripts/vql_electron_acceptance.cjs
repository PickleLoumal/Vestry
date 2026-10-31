// Attach to the single running Electron renderer. Never launch or close it.
const fs = require('node:fs');
const path = require('node:path');
const out = path.resolve('artifacts/vql-implementation');
const prompt = process.env.VQL_ACCEPTANCE_PROMPT || '全面分析我的财物状况';
const scenario = process.env.VQL_ACCEPTANCE_SCENARIO || 'financial';
const thread = crypto.randomUUID();
let sequence = 0;
const pending = new Map();
let socket;
async function call(method, params = {}) {
  const id = ++sequence;
  const result = new Promise((resolve, reject) => pending.set(id, {resolve, reject}));
  socket.send(JSON.stringify({id, method, params}));
  return result;
}
async function evaluate(expression) {
  const result = await call('Runtime.evaluate', {expression, awaitPromise:true, returnByValue:true});
  if (result.exceptionDetails) throw new Error(JSON.stringify(result.exceptionDetails));
  return result.result.value;
}
(async () => {
  const targets = await (await fetch('http://127.0.0.1:9337/json/list')).json();
  const pages = targets.filter(target => target.type === 'page');
  if (pages.length !== 1) throw new Error(`Expected one existing Electron page, got ${pages.length}`);
  socket = new WebSocket(pages[0].webSocketDebuggerUrl);
  socket.addEventListener('message', event => {
    const message = JSON.parse(event.data);
    const request = pending.get(message.id);
    if (request) {
      pending.delete(message.id);
      message.error ? request.reject(new Error(JSON.stringify(message.error))) : request.resolve(message.result);
    }
  });
  await new Promise((resolve,reject) => {socket.onopen=resolve; socket.onerror=reject});
  await call('Network.setCookies', {cookies: ['http://127.0.0.1:5176','http://127.0.0.1:8657'].flatMap(url => [
    {url, name:'vestry_session', value:process.env.VESTRY_E2E_COOKIE, httpOnly:true, sameSite:'Lax'},
    {url, name:'vestry_desktop_startup', value:process.env.VESTRY_E2E_STARTUP, httpOnly:true, sameSite:'Lax'},
  ])});
  await call('Page.navigate', {url:`http://127.0.0.1:5176/chat?session=${thread}`});
  const readyUntil = Date.now()+45000;
  while (Date.now()<readyUntil) {
    if (await evaluate("document.readyState === 'complete' && location.origin === 'http://127.0.0.1:5176'")) break;
    await new Promise(resolve=>setTimeout(resolve,200));
  }
  await evaluate(`import('/src/shared/userStorage.ts').then(m=>m.markFirstEntryWelcomeSeen('d3f2cf12-6237-45d7-8224-03781e59cb80'))`);
  await evaluate(`import('/src/lib/telemetry.ts').then(m=>m.setTelemetryPreferences({productAnalytics:false,crashReports:false,includeDiagnosticsByDefault:false}))`);
  await call('Page.reload');
  const chatDeadline=Date.now()+45000;
  let chatReady=false;
  while(Date.now()<chatDeadline) {
    chatReady=await evaluate("Boolean(document.body?.textContent.includes('Unlimited')) && !document.querySelector('[data-testid=root-fatal-error]')");
    if(chatReady) break;
    await new Promise(resolve=>setTimeout(resolve,250));
  }
  if(!chatReady) throw new Error('Existing ChatPage did not become ready');
  await evaluate(`(async()=>{
    const {ChatWsClient}=await import('/src/shared/api/ws.ts');
    const report=window.__vqlAcceptance={session_id:${JSON.stringify(thread)},prompt:${JSON.stringify(prompt)},events:[],electron:true,done:false};
    let ready,fail;
    const replay=new Promise((resolve,reject)=>{ready=resolve;fail=reject});
    const client=window.__vqlClient=new ChatWsClient({
      onReplayComplete:ready, onBootstrapError:fail,
      onProtocolViolation:error=>report.events.push({protocol_error:String(error)}),
      onSidecarEnvelope:({event})=>{
        if(event.event==='answer_document') report.answer_event=event;
        if(['tool_call','tool_result','tool_permission_request'].includes(event.event))
          report.events.push({ms:performance.now()-report.started,event:event.event,name:event.tool_name,status:event.status});
      },
      onTurnCompleted:message=>{report.terminal=message;report.elapsed_ms=performance.now()-report.started;report.done=true},
    });
    client.connect(${JSON.stringify(thread)},0);
    await Promise.race([replay,new Promise((_,reject)=>setTimeout(()=>reject(new Error('Replay timed out')),20000))]);
    report.started=performance.now();
    await client.request({id:crypto.randomUUID(),method:'turn/start',params:{
      threadId:${JSON.stringify(thread)},clientUserMessageId:crypto.randomUUID(),
      input:[{type:'text',text:report.prompt,textElements:[]}],model:'deepseek-flash',effort:'high'
    }});
  })()`);
  console.log(JSON.stringify({session_id:thread,prompt,started:true}));
  const deadline=Date.now()+480000;
  let done=false;
  while(Date.now()<deadline) {
    done=await evaluate('window.__vqlAcceptance.done');
    if(done) break;
    await new Promise(resolve=>setTimeout(resolve,1000));
  }
  await new Promise(resolve=>setTimeout(resolve,1500));
  const report=await evaluate(`({...window.__vqlAcceptance,
    url:location.href,body:document.body.innerText,
    native_tables:document.querySelectorAll('[data-vql-result]').length,
    table_rows:Array.from(document.querySelectorAll('[data-vql-result]')).map(t=>t.querySelectorAll('tbody tr').length),
    proposal_cards:document.querySelectorAll('[data-proposal-item],[data-proposal-stack]').length
  })`);
  fs.writeFileSync(path.join(out,`electron-${scenario}-result.json`),JSON.stringify(report,null,2));
  const screenshot=await call('Page.captureScreenshot',{format:'png'});
  fs.writeFileSync(path.join(out,`electron-${scenario}.png`),Buffer.from(screenshot.data,'base64'));
  await evaluate('window.__vqlClient.close()');
  socket.close();
  console.log(JSON.stringify({session_id:thread,elapsed_ms:report.elapsed_ms,native_tables:report.native_tables,table_rows:report.table_rows,terminal:report.terminal,events:report.events}));
  if (!done || !report.answer_event || report.events.some(e=>e.protocol_error) || report.proposal_cards || report.native_tables===0) process.exitCode=1;
})().catch(error=>{console.error(error);socket?.close();process.exitCode=1});
