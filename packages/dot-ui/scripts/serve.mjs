import http from 'node:http';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
const root = fileURLToPath(new URL('../', import.meta.url));
const port = Number(process.argv[2] ?? 5199);
export const runtimeHeaders = {
  'Cross-Origin-Opener-Policy': 'same-origin', 'Cross-Origin-Embedder-Policy': 'require-corp',
  'Cross-Origin-Resource-Policy': 'same-origin', 'X-Content-Type-Options': 'nosniff', 'Cache-Control': 'no-store',
  'Content-Security-Policy': "default-src 'none'; script-src 'self' 'wasm-unsafe-eval'; style-src 'self' 'unsafe-inline'; connect-src 'self'; worker-src 'self' blob:; frame-src 'self'; font-src 'self'; img-src 'self' data: blob:; base-uri 'none'; frame-ancestors 'self'",
};
const mime = { '.html': 'text/html', '.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css',
  '.json': 'application/json', '.wasm': 'application/wasm', '.data': 'application/octet-stream', '.woff': 'font/woff',
  '.woff2': 'font/woff2', '.svg': 'image/svg+xml', '.png': 'image/png', '.webp': 'image/webp', '.jpg': 'image/jpeg', '.gif': 'image/gif' };
const routes = [ ['/dot-ui/', 'dist/runtime'], ['/sdk/', 'dist/sdk'], ['/demo/', 'examples'] ];
http.createServer((request, response) => {
  const sendError = (status, message) => { response.writeHead(status, { ...runtimeHeaders, 'Content-Type': 'text/plain' }); response.end(message); };
  if (!['GET', 'HEAD'].includes(request.method)) return sendError(405, 'Method not allowed');
  try {
    const url = new URL(request.url, `http://127.0.0.1:${port}`);
    if (url.pathname === '/') { response.writeHead(302, { ...runtimeHeaders, Location: '/demo/index.html' }); response.end(); return; }
    const route = routes.find(([prefix]) => url.pathname.startsWith(prefix));
    if (!route) return sendError(404, 'Not found');
    const [prefix, directory] = route;
    const base = path.join(root, directory);
    const file = path.resolve(base, decodeURIComponent(url.pathname.slice(prefix.length)));
    if (!file.startsWith(base + path.sep)) return sendError(400, 'Invalid path');
    if (!fs.existsSync(file) || !fs.statSync(file).isFile()) return sendError(404, 'Not found');
    response.writeHead(200, { ...runtimeHeaders, 'Content-Type': mime[path.extname(file)] ?? 'application/octet-stream', 'Content-Length': fs.statSync(file).size });
    if (request.method === 'HEAD') response.end(); else fs.createReadStream(file).pipe(response);
  } catch { sendError(400, 'Invalid request'); }
}).listen(port, '127.0.0.1', () => console.log(`Dot SDK integration demo: http://127.0.0.1:${port}/demo/index.html`));
