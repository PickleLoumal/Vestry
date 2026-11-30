import type { Socket } from 'node:net'
import { Agent, createServer, type IncomingMessage, type ServerResponse } from 'node:http'
import { existsSync } from 'node:fs'
import { realpath } from 'node:fs/promises'
import { isAbsolute, join, relative, resolve, sep } from 'node:path'
import { timingSafeEqual } from 'node:crypto'
import { parse } from 'cookie'
import serveStatic from 'serve-static'
import { createProxyServer } from 'http-proxy-3'

/** The stable browser origin belongs to Electron; Python owns only the API.
 * Native HTTP forwarding preserves streaming, redirects, cookies and upgrades.
 */
export async function startRendererServer(options: {
  port: number
  socketPath: string
  staticRoot: string
  startupToken: string
  reportUnavailable?: (error: unknown) => boolean
  onAvailable?: () => void
}) {
  if (!existsSync(join(options.staticRoot, 'index.html'))) throw new Error('Desktop frontend build is missing')
  const physicalRoot = await realpath(options.staticRoot)
  const files = serveStatic(options.staticRoot, { index: false, redirect: false, dotfiles: 'deny' })
  const agent = new Agent({ keepAlive: true })
  const proxy = createProxyServer({ target: { socketPath: options.socketPath, protocol: 'http:', host: '127.0.0.1', port: options.port }, agent, ws: true })
  let backendUnavailable: boolean | undefined
  const unavailable = (res: ServerResponse, error: unknown) => {
    if (res.destroyed) return
    if (res.headersSent) { res.destroy(); return }
    if (error instanceof Error && 'syscall' in error && error.syscall === 'connect') {
      if (!backendUnavailable && options.reportUnavailable?.(error)) backendUnavailable = true
      res.setHeader('X-Vestry-Backend-Unavailable', '1')
    }
    res.writeHead(503, { 'content-type': 'application/json', 'cache-control': 'no-store' })
    res.end(JSON.stringify({ detail: 'Backend is unavailable' }))
  }
  // http-proxy-3 forwards downstream WebSocket socket errors to this event
  // even when proxy.ws has a per-request callback. Without an owner here its
  // default listener rethrows ECONNRESET in Electron's main process.
  proxy.on('error', (error, _req, response) => {
    if ('writeHead' in response) unavailable(response, error)
    else response.destroy()
  })
  // http-proxy handles connection/request errors, but a response that breaks
  // after headers otherwise leaves its downstream response open indefinitely.
  proxy.on('proxyRes', (upstream, _req, res) => {
    if (backendUnavailable !== false) {
      backendUnavailable = false
      options.onAvailable?.()
    }
    upstream.once('error', error => unavailable(res, error))
  })
  const forward = (req: IncomingMessage, res: ServerResponse) => proxy.web(req, res, {}, error => unavailable(res, error))
  const serve = async (req: IncomingMessage, res: ServerResponse) => {
    let pathname: string
    try { pathname = new URL(req.url ?? '/', 'http://localhost').pathname }
    catch { res.writeHead(400); res.end(); return }
    const document = ['GET', 'HEAD'].includes(req.method ?? '') &&
      (pathname === '/' || (req.headers.accept?.toLowerCase().includes('text/html') && !pathname.split('/').at(-1)?.includes('.')))
    const originalUrl = req.url
    if (document) req.url = '/index.html'
    // API cookies remain checked by Python. Retain the existing installation
    // token check when a static response is served before Python is available.
    const token = parse(req.headers.cookie ?? '').vestry_desktop_startup ?? ''
    const supplied = Buffer.from(token)
    const expected = Buffer.from(options.startupToken)
    const authenticated = supplied.length === expected.length && timingSafeEqual(supplied, expected)
    if (!authenticated) {
      req.url = originalUrl
      forward(req, res)
      return
    }
    // Preserve the Python host's physical-root boundary, including symlinks.
    let candidate: string
    try {
      candidate = await realpath(resolve(physicalRoot, '.' + decodeURIComponent(document ? '/index.html' : pathname)))
    } catch (error) {
      req.url = originalUrl
      if (error instanceof URIError) { res.writeHead(400); res.end(); return }
      forward(req, res)
      return
    }
    const withinRoot = relative(physicalRoot, candidate)
    if (withinRoot === '..' || withinRoot.startsWith('..' + sep) || isAbsolute(withinRoot)) {
      res.writeHead(404); res.end(); return
    }
    files(req, res, error => {
      req.url = originalUrl
      if (error) { res.writeHead((error as { status?: number }).status ?? 500); res.end(); return }
      forward(req, res)
    })
  }
  const server = createServer((req, res) => { void serve(req, res).catch(error => unavailable(res, error)) })
  const connections = new Set<Socket>()
  server.on('connection', socket => { connections.add(socket); socket.once('close', () => connections.delete(socket)) })
  server.on('upgrade', (req, socket, head) => proxy.ws(req, socket, head, {}, () => socket.destroy()))
  await new Promise<void>((resolve, reject) => { server.once('error', reject); server.listen(options.port, '127.0.0.1', () => { server.off('error', reject); resolve() }) })
  return { close: async () => { proxy.close(); agent.destroy(); for (const socket of connections) socket.destroy(); await new Promise<void>(resolve => server.close(() => resolve())) } }
}
