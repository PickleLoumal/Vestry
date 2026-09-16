import {bundle} from '@remotion/bundler';
import {renderMedia, renderStill, selectComposition} from '@remotion/renderer';
import path from 'node:path';
import {mkdir} from 'node:fs/promises';
import {fileURLToPath} from 'node:url';
import {existsSync} from 'node:fs';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
await mkdir(path.join(root, 'out'), {recursive: true});
const serveUrl = await bundle({entryPoint: path.join(root, 'src/index.tsx'),
  publicDir: path.join(root, 'public'), outDir: path.join(root, 'build')});
const macChrome = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const browserExecutable = process.env.CHROME_PATH || (existsSync(macChrome) ? macChrome : undefined);
const composition = await selectComposition({serveUrl, id: 'Leviathanvestry', browserExecutable});
if (process.argv[2] === 'stills') {
  for (const second of [3, 9, 16, 23, 29, 33, 39, 45, 52]) {
    await renderStill({serveUrl, composition, frame: second * 30, browserExecutable,
      output: path.join(root, `out/frame-${String(second).padStart(2, '0')}.png`)});
    console.log(`Still ${second}s ready`);
  }
} else {
  let last = -1;
  await renderMedia({serveUrl, composition, codec: 'h264', crf: 17,
    pixelFormat: 'yuv420p', audioCodec: 'aac', audioBitrate: '320k',
    colorSpace: 'bt709', browserExecutable, concurrency: 4,
    outputLocation: path.join(root, 'out/Leviathanvestry-Launch-1080p.mp4'),
    onProgress: ({progress}) => {
      const p = Math.floor(progress * 20) * 5;
      if (p !== last) {console.log(`Render ${p}%`); last = p;}
    }});
  console.log('Video ready');
}
