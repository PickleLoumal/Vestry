import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { fileURLToPath } from 'node:url';
const output = path.resolve(process.argv[2] ?? fileURLToPath(new URL('../dist/runtime', import.meta.url)));
const manifest = JSON.parse(fs.readFileSync(path.join(output, 'distribution.json'), 'utf8'));
const failures = [];
for (const file of manifest.files) {
  const resolved = path.resolve(output, file.path);
  if (!resolved.startsWith(output + path.sep)) throw Error('Invalid manifest path');
  try {
    const bytes = fs.readFileSync(resolved);
    if (bytes.length !== file.bytes || crypto.createHash('sha256').update(bytes).digest('hex') !== file.sha256) failures.push(file.path);
  } catch { failures.push(file.path); }
}
if (failures.length) throw Error(`Distribution verification failed: ${failures.join(', ')}`);
console.log(`Verified SHA-256 and byte length of ${manifest.files.length} distribution files.`);
