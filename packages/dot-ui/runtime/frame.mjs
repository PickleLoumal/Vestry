import * as shared from './assets/app-shared-5d8e744d1fa1.js';
import * as theme from './assets/app-initial-74096abaa6b3.js';
import * as room from './assets/native-room-1f624f1690af.js';
import { DotHeader } from './assets/room-view-eed2cf4d9c5c.js';
import { l as initColors, c as orbitMessageColors, s as orbitStyles } from './assets/aeon-appearance-colors-99f07e7a5842.js';
import * as hostStyles from './assets/mcp-app-host-styles-c6a9de3edf62.js';
import { RpcPeer } from './sdk/rpc.js';

const BRIDGE_ID = 'vestry-dot-ui/1';
let peer, root, queryClient, controller, characterHandle, renderOptions;
let options, appearance, appearanceEngine, epoch = 0, disposed = false;
const mediaQuery = matchMedia('(prefers-reduced-motion: reduce)');
const listeners = new Set();
let subscribed = false;
const event = data => peer?.emit('event', data);
const reportError = error => {
  event({ type: 'error', message: String(error?.message ?? error) });
  console.error(error);
};
addEventListener('error', e => reportError(e.error ?? e.message));
addEventListener('unhandledrejection', e => reportError(e.reason));

theme.dotInitTheme(); shared.dotInitIntl(); shared.dotInitScopes(); shared.dotInitAppScope();
shared.dotInitThreadScope(); shared.dotInitRouteScope(); shared.dotInitQuery();
shared.dotInitReactQuery(); shared.dotInitAuthContext();
room.dotInitRoom(); room.dotInitComposer(); room.dotInitController();
theme.dotInitCharacter(); theme.dotInitTransportError(); theme.oy(); shared.NT(); initColors(); hostStyles.t();
shared.dotSeedPersisted({}, () => {});
const React = shared.vdn(), h = React.createElement, { createRoot } = shared.dcn();
const history = shared.dotMemoryHistory({ initialEntries: ['/dot-runtime'] });
const sourceClient = Object.fromEntries(['getRoom', 'messages', 'send', 'markRead', 'sendTyping', 'react'].map(method => [method, async (...args) => {
  const params = method === 'getRoom' || method === 'markRead' ? args[0] :
    method === 'sendTyping' ? [args[0], true] :
    method === 'messages' ? [args[0], args[1] ?? {}] :
    method === 'send' ? [args[0], args[1] ?? {}] : args;
  try { return await peer.request(method, params); }
  catch (error) {
    // Preserve original instanceof/status/idempotent-retry branches after crossing the frame boundary.
    if (error.name === 'AbortError') throw error;
    throw new theme.DotNativeTransportError(error.message, error.status, error);
  }
}]));

async function resolveAppearance(character) {
  if (character?.state) {
    if (!(character.state instanceof Uint8Array) || character.state.length > 65536) throw Error('Invalid original appearance bytes');
    return character.state;
  }
  if (!appearanceEngine) {
    const url = new URL('./assets/orbit-character-361454329b588d31/runtime/orbit-characters.mjs', import.meta.url);
    const { default: createOrbitModule } = await import(url.href);
    appearanceEngine = await createOrbitModule({ locateFile: file => new URL(file, url).href });
  }
  const presets = appearanceEngine.hereCharacters();
  const id = character?.presetId ?? presets[0]?.id;
  if (!presets.some(preset => preset.id === id)) throw Error(`Unknown original character preset: ${id}`);
  return appearanceEngine.presetAppearance(id);
}

function SourceSurface({ config }) {
  const nativeStyles = React.useMemo(() => hostStyles.dotReadHostStyles(), [config.colorMode]);
  const [sessionController] = React.useState(() => config.mode === 'chat' ? room.dotCreateController({
    roomId: config.roomId, accountUserId: config.accountUserId, locale: config.locale ?? 'en-US',
    client: sourceClient,
    subscribeToUpdates(callbacks) {
      listeners.add(callbacks); callbacks.onSubscribedChange(subscribed);
      return () => { listeners.delete(callbacks); callbacks.onSubscribedChange(false); };
    },
    renderComposerSurface: room.DotComposer,
    openLink: url => event({ type: 'open-link', url }),
  }) : null);
  controller = sessionController;
  React.useEffect(() => {
    event({ type: 'ready' });
    return () => { sessionController?.dispose(); characterHandle = undefined; };
  }, [sessionController]);
  const avatar = h(theme.DotCharacter, {
    state: appearance, active: config.active ?? true, renderOffscreen: true,
    reducedMotion: mediaQuery.matches, framing: config.character?.framing ?? 'content',
    allowDrag: config.character?.allowDrag ?? false,
    onReady: handle => { characterHandle = handle; event({ type: 'character-ready' }); },
    onFailure: () => reportError(Error('Original character renderer failed')),
  });
  if (config.mode === 'character') return h('div', { id: 'character-mount' }, avatar);
  const colors = orbitMessageColors('cyan');
  return h('div', { className: 'relative flex h-full min-h-0 flex-col', style: { ...nativeStyles, ...orbitStyles('cyan') } },
    h('div', { className: 'min-h-0 flex-1 [--messaging-header-inset:calc(var(--spacing)*28*var(--orbit-messaging-header-progress,1))]' },
      h(room.DotRoom, {
        controller: sessionController, active: config.active ?? true,
        initialMessages: config.initialMessages ?? [], initialMessageEntrance: config.initialMessageEntrance,
        showEmptyState: false, colorScheme: { outgoingMessage: colors, sendButton: colors },
        header: h(DotHeader, { conversationId: null, roomId: config.roomId, draft: { name: config.name ?? 'dot' }, avatar }),
      })));
}
function SourcePage() {
  const [config, setConfig] = React.useState(options);
  renderOptions = () => setConfig({ ...options, epoch, reducedMotion: mediaQuery.matches });
  return h(SourceSurface, { key: config.epoch ?? 0, config });
}
async function mount(config) {
  if (root) throw Error('Dot runtime is already mounted');
  if (!config || !['chat', 'character'].includes(config.mode) || !config.roomId || !config.accountUserId) throw Error('Invalid Dot mount options');
  options = config;
  appearance = await resolveAppearance(config.character);
  if (disposed) throw new DOMException('Dot frame removed', 'AbortError');
  theme.dotApplyTheme(document, theme.dotThemeDefaults, config.colorMode ?? 'light', null);
  document.documentElement.lang = config.locale ?? 'en-US';
  queryClient = new shared.DotQueryClient({ defaultOptions: { queries: { retry: false } } });
  root = createRoot(document.getElementById('root'));
  const authValue = { ...shared.dotEmptyAuthState(), isLoading: false, isCopilotApiAvailable: false, accountId: null, userId: null, computeResidency: null };
  const route = { pathname: '/dot-runtime', search: '', hash: '', state: null, key: 'dot', routeKind: 'other', routeTemplate: '/dot-runtime' };
  root.render(h(shared.DotAuthContext, { value: authValue },
    h(shared.DotReactQueryProvider, { client: queryClient }, h(shared.MT, null, h(theme.ay, null,
      h(shared.DotIntlProvider, { locale: config.locale ?? 'en-US', messages: {} },
        h(shared.DotScopeQueryProvider, { queryClient },
          h(shared.DotScopeProvider, { scope: shared.dotAppScope, value: {} },
            h(shared.DotScopeProvider, { scope: shared.dotThreadScope, value: { clientThreadId: `dot:${config.roomId}`, routeConversationId: null } },
              h(shared.DotScopeProvider, { scope: shared.dotRouteScope, value: route },
                h(shared.DotScopeProvider, { scope: theme.Vnn, value: { kind: 'other', routeConversationId: null, browserTabMentionConversationId: null } },
                  h(shared.DotRouter, { location: history.location, navigator: history }, h(SourcePage)))))))))))));
  // Wait for the source root commit before acknowledging the mount.
  await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
}
const handlers = {
  mount,
  async updateOptions(next) {
    if (!options) throw Error('Dot runtime not mounted');
    const defined = Object.fromEntries(Object.entries(next).filter(([, value]) => value !== undefined));
    if (Object.hasOwn(defined, 'character')) appearance = await resolveAppearance(defined.character);
    Object.assign(options, defined);
    theme.dotApplyTheme(document, theme.dotThemeDefaults, options.colorMode ?? 'light', null);
    renderOptions?.();
  },
  setDraft(text) { if (!controller) throw Error('DotChat not mounted'); controller.services.composer.text(controller.roomId, String(text)); },
  async sendDraft() { if (!controller) throw Error('DotChat not mounted'); await controller.services.composer.send(controller.roomId); },
  reaction() { if (!characterHandle) throw Error('Original character is not ready'); return characterHandle.request({ action: 'reaction' }); },
  replay() { epoch++; renderOptions?.(); },
};
function connect(e) {
  if (peer || e.source !== parent || e.origin !== location.origin || e.data?.bridge !== BRIDGE_ID || e.data?.type !== 'connect' || !e.ports[0]) return;
  removeEventListener('message', connect);
  peer = new RpcPeer(e.ports[0], handlers, (method, params) => {
    for (const callbacks of listeners) {
      if (method === 'update') callbacks.onUpdate(params);
      if (method === 'subscribed') callbacks.onSubscribedChange(Boolean(params));
    }
    if (method === 'subscribed') subscribed = Boolean(params);
  });
}
const preferenceChanged = () => renderOptions?.();
mediaQuery.addEventListener('change', preferenceChanged);
addEventListener('message', connect);
addEventListener('pagehide', () => {
  disposed = true; removeEventListener('message', connect); mediaQuery.removeEventListener('change', preferenceChanged);
  controller?.dispose(); root?.unmount(); queryClient?.clear(); listeners.clear(); peer?.close();
});
parent.postMessage({ bridge: BRIDGE_ID, type: 'hello' }, location.origin);
