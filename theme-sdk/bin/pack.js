// Checks a theme the way Dashb does (dashb/theme.py) and zips it.

import { createHash } from 'node:crypto';
import { existsSync, readdirSync, readFileSync } from 'node:fs';
import { join, posix, relative, resolve, sep } from 'node:path';
import { zipSync } from 'fflate';
import { knownMetrics } from './fake-server.js';
import { readManifest } from './manifest.js';

export { checkManifest } from './manifest.js';

const MAX_BYTES = 50 * 1024 * 1024;
const MAX_ENTRIES = 2000;

function listFiles(folder) {
  return readdirSync(folder, { withFileTypes: true }).flatMap((entry) => {
    const path = join(folder, entry.name);
    // Hidden files are tools' own: .git, .DS_Store and so on.
    if (entry.name.startsWith('.')) {
      return [];
    }
    return entry.isDirectory() ? listFiles(path) : [path];
  });
}

/**
 * Check and zip a theme folder. The same files always give the same bytes, so a checksum
 * can be compared between computers. Returns the zip, and warnings that don't prevent
 * publishing. Throws if Dashb would refuse the theme.
 *
 * Leaves out hidden files, zips next to theme.json (usually earlier results) and the paths
 * in `exclude`.
 */
export function packTheme(folder, { exclude = [] } = {}) {
  const root = resolve(folder);
  const manifest = readManifest(root);
  if (existsSync(join(root, 'node_modules')) || existsSync(join(root, 'package.json'))) {
    throw new Error('This looks like source code. Pack the built theme instead, such as dist/');
  }

  const excluded = new Set(exclude.map((path) => resolve(path)));
  const files = listFiles(root)
    .filter((path) => !excluded.has(path))
    .map((path) => [relative(root, path).split(sep).join('/'), path])
    .filter(([name]) => !/^[^/]+\.zip$/i.test(name))
    .map(([name, path]) => [name, readFileSync(path)])
    .sort(([a], [b]) => (a < b ? -1 : 1));
  const size = files.reduce((total, [, content]) => total + content.length, 0);
  if (files.length > MAX_ENTRIES || size > MAX_BYTES) {
    throw new Error(`A theme can have at most ${MAX_ENTRIES} files and 50 MB`);
  }

  // Compared with what was packed, so that hidden files and names that only match on
  // Windows, where case doesn't matter, are caught too.
  const names = new Set(files.map(([name]) => name));
  for (const [key, file] of [
    ['entry', manifest.entry || 'index.html'],
    ['preview', manifest.preview],
  ]) {
    if (file && (file.split('/').includes('..') || !names.has(posix.normalize(file)))) {
      throw new Error(`theme.json: "${key}" file not found: ${file}`);
    }
  }

  const known = knownMetrics();
  const declared = [...(manifest.metrics.required ?? []), ...(manifest.metrics.optional ?? [])];
  const warnings = declared
    .filter((pattern) => {
      const plain = pattern.replace(/\[.*\]/, '');
      return plain.endsWith('*')
        ? !known.some((name) => name.startsWith(plain.slice(0, -1)))
        : !known.includes(plain);
    })
    .map((pattern) => `"${pattern}" is not a metric this SDK knows`);
  if (!manifest.preview) {
    warnings.push('no "preview" image, so theme lists will show none');
  }

  const zip = zipSync(Object.fromEntries(files), { level: 9, mtime: new Date(2000, 0, 1) });
  return { manifest, zip, sha256: createHash('sha256').update(zip).digest('hex'), warnings };
}
