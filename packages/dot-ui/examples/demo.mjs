import { createDotFrame } from '../sdk/index.js';
import { createDemoTransport } from './fixture.mjs';
const fixture = createDemoTransport(), status = document.getElementById('status');
let mode = 'light', active = true, character, disposed = false;
const fail = error => { status.textContent = error.message; status.dataset.lastError = error.stack ?? String(error); console.error(error); };
const handle = createDotFrame(document.getElementById('chat'), {
  runtimeUrl: '/dot-ui/frame.html', transport: fixture.transport,
  options: { mode: 'chat', roomId: 'demo', accountUserId: 'me', name: 'dot', initialMessages: fixture.initialMessages, initialMessageEntrance: 'ready' },
  onEvent(event) {
    if (event.type === 'error') fail(Error(event.message));
    if (event.type === 'character-ready') { document.getElementById('reaction').disabled = false; status.dataset.characterReady = 'true'; }
    if (event.type === 'ready') status.textContent = '原包 UI · SDK 数据接口 · 本地演示';
    if (event.type === 'open-link') { const url = new URL(event.url, location.href); if (['https:', 'http:'].includes(url.protocol)) window.open(url.href, '_blank', 'noopener'); }
  },
});
await handle.ready;
for (const button of document.querySelectorAll('footer button')) if (button.id !== 'reaction') button.disabled = false;
document.getElementById('play').onclick = async e => {
  e.currentTarget.disabled = true;
  try { await handle.setDraft('Hi, dot 👋'); await new Promise(resolve => setTimeout(resolve, 700)); if (!disposed) await handle.sendDraft(); }
  catch (error) { fail(error); } finally { if (!disposed) document.getElementById('play').disabled = false; }
};
document.getElementById('receive').onclick = () => fixture.receive();
document.getElementById('typing').onclick = e => { e.currentTarget.textContent = fixture.toggleTyping() ? '停止 typing' : '显示 typing'; };
document.getElementById('reaction').onclick = () => handle.reaction().then(result => { status.dataset.reactionResult = String(result.reaction); }).catch(fail);
document.getElementById('theme').onclick = e => { mode = mode === 'light' ? 'dark' : 'light'; e.currentTarget.textContent = mode === 'light' ? '切换深色' : '切换浅色'; void handle.update({ colorMode: mode }).catch(fail); };
document.getElementById('pause').onclick = e => { active = !active; e.currentTarget.textContent = active ? '暂停' : '继续'; void handle.update({ active }).catch(fail); };
document.getElementById('failure').onclick = () => { fixture.failNext(); status.textContent = '下一条消息会进入原包 failed 状态，可点击原包重试'; };
document.getElementById('replay').onclick = () => handle.replay().catch(fail);
document.getElementById('character').onclick = () => {
  document.getElementById('character-dialog').showModal();
  character = createDotFrame(document.getElementById('character-mount'), { runtimeUrl: '/dot-ui/frame.html',
    options: { mode: 'character', roomId: 'character', accountUserId: 'me', colorMode: mode, character: { allowDrag: true } },
    onEvent: event => { if (event.type === 'error') fail(Error(event.message)); },
  });
};
function closeCharacter() { character?.destroy(); character = undefined; document.getElementById('character-dialog').close(); }
document.getElementById('close-character').onclick = closeCharacter;
document.getElementById('character-dialog').addEventListener('close', () => { character?.destroy(); character = undefined; });
addEventListener('pagehide', () => { disposed = true; character?.destroy(); handle.destroy(); fixture.dispose(); });
