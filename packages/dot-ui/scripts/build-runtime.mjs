import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';
const packageRoot = fileURLToPath(new URL('../', import.meta.url));
const repoRoot = path.resolve(packageRoot, '../..');
const args = process.argv.slice(2);
function argument(name, fallback) { const i = args.indexOf(name); return i < 0 ? fallback : args[i + 1]; }
const archive = path.resolve(argument('--archive', path.join(repoRoot, '.codex-analysis/codex-26.928.20755-dot')));
const output = path.resolve(argument('--output', path.join(packageRoot, 'dist/runtime')));
const pinned = JSON.parse(fs.readFileSync(path.join(packageRoot, 'provenance/source-lock.json'), 'utf8'));
const identity = JSON.parse(fs.readFileSync(path.join(archive, 'manifest/artifact.json'), 'utf8'));
if (identity.sha256 !== pinned.artifact.sha256 || identity.version !== pinned.artifact.version) throw Error('ASAR identity does not match the pinned Dot runtime');
if (output === archive || output.startsWith(archive + path.sep) || output === packageRoot || output === repoRoot) throw Error('Output must be separate from preserved source and package source');
const sourceAssets = path.join(archive, 'raw/extracted/webview/assets');
const hash = bytes => crypto.createHash('sha256').update(bytes).digest('hex');
// Verify every narrow bridge before copying any generated output. No original body is rewritten.
const bridges = pinned.bridges.map(record => {
  const raw = fs.readFileSync(path.join(sourceAssets, record.file));
  if (hash(raw) !== record.rawSha256) throw Error(`Source hash changed: ${record.file}`);
  const source = raw.toString('utf8');
  const insertion = '\n' + record.insertion + '\n';
  const offset = source.lastIndexOf('//# sourceMappingURL=');
  if (offset < 0) throw Error(`Missing export insertion boundary: ${record.file}`);
  const derived = source.slice(0, offset) + insertion + source.slice(offset);
  if (derived.replace(insertion, '') !== source) throw Error(`Unexpected source mutation: ${record.file}`);
  return { ...record, derived, derivedSha256: hash(derived), sourceBodyUnchanged: true };
});
fs.mkdirSync(output, { recursive: true });
// Preserve all lazy imports and document/module-relative sidecars. Generated assets are git-ignored.
fs.cpSync(sourceAssets, path.join(output, 'assets'), { recursive: true, mode: fs.constants.COPYFILE_FICLONE });
for (const record of bridges) fs.writeFileSync(path.join(output, 'assets', record.file), record.derived);
for (const name of ['frame.html', 'frame.mjs', 'boundary.css']) fs.copyFileSync(path.join(packageRoot, 'runtime', name), path.join(output, name));
fs.cpSync(path.join(packageRoot, 'dist/sdk'), path.join(output, 'sdk'), { recursive: true });
const files = [];
function inventory(directory) {
  for (const name of fs.readdirSync(directory).sort()) {
    const file = path.join(directory, name), stat = fs.statSync(file);
    if (stat.isDirectory()) inventory(file);
    else if (name !== 'distribution.json') files.push({ path: path.relative(output, file).split(path.sep).join('/'), bytes: stat.size, sha256: hash(fs.readFileSync(file)) });
  }
}
inventory(output);
fs.writeFileSync(path.join(output, 'distribution.json'), JSON.stringify({ artifact: pinned.artifact,
  bridges: bridges.map(({ derived, ...record }) => record),
  sourceAssets: 'raw/extracted/webview/assets (complete, including lazy imports)',
  files, bytes: files.reduce((sum, file) => sum + file.bytes, 0) }, null, 2));
console.log(`Dot runtime built: ${files.length} files, ${(files.reduce((sum, file) => sum + file.bytes, 0) / 1024 / 1024).toFixed(1)} MiB\n${output}`);
