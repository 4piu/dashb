// Checks a theme the way Dashb does (dashb/theme.py) and zips it.

import { createHash } from 'node:crypto';
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs';
import { join, relative, resolve, sep } from 'node:path';
import { zipSync } from 'fflate';
import { knownMetrics } from './fake-server.js';

const API_VERSION = 1;
const MAX_BYTES = 50 * 1024 * 1024;
const MAX_ENTRIES = 2000;
const ID = /^(?!(?:con|prn|aux|nul|com[0-9]|lpt[0-9])$)[a-z0-9][a-z0-9-]{0,63}$/;
const VERSION =
  /^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(-[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?(\+[0-9A-Za-z-]+(\.[0-9A-Za-z-]+)*)?$/;
const METRIC = /^([^*]+\*?|\*)$/;

/** Throws if a parsed theme.json breaks the rules. */
export function checkManifest(manifest) {
  const fail = (message) => {
    throw new Error(`theme.json: ${message}`);
  };
  const text = (key) => {
    const value = manifest[key] ?? '';
    return typeof value === 'string' ? value.trim() : fail(`"${key}" must be text`);
  };
  if (!manifest || typeof manifest !== 'object' || Array.isArray(manifest)) {
    fail('must contain a JSON object');
  }
  if (manifest.apiVersion !== API_VERSION) {
    fail(`"apiVersion" must be ${API_VERSION}`);
  }
  if (typeof manifest.id !== 'string' || !ID.test(manifest.id)) {
    fail('"id" must be 1-64 lowercase letters, digits or "-", starting with a letter or digit');
  }
  if (!text('name')) {
    fail('"name" is missing');
  }
  if (!VERSION.test(text('version'))) {
    fail('"version" must look like 1.2.3');
  }
  if (/[/\\:]/.test(text('entry'))) {
    fail('"entry" must be a file next to theme.json');
  }
  if (text('homepage') && !/^https?:\/\//.test(text('homepage'))) {
    fail('"homepage" must be a web address');
  }
  ['description', 'author', 'preview'].forEach(text);
  const { metrics } = manifest;
  if (!metrics || typeof metrics !== 'object' || Array.isArray(metrics)) {
    fail('"metrics" is missing');
  }
  for (const key of ['required', 'optional']) {
    const names = metrics[key] ?? [];
    if (!Array.isArray(names) || !names.every((n) => typeof n === 'string' && METRIC.test(n))) {
      fail(`"metrics.${key}" must be a list of metric names, with "*" only at the end`);
    }
  }
}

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
 */
export function packTheme(folder) {
  const root = resolve(folder);
  let manifest;
  try {
    manifest = JSON.parse(readFileSync(join(root, 'theme.json'), 'utf8').replace(/^\uFEFF/, ''));
  } catch (error) {
    throw new Error(`theme.json can't be read: ${error.message}`);
  }
  checkManifest(manifest);

  for (const key of ['entry', 'preview']) {
    const file = manifest[key]?.trim() || (key === 'entry' ? 'index.html' : '');
    const path = resolve(root, file);
    if (file && !(path.startsWith(root + sep) && existsSync(path) && statSync(path).isFile())) {
      throw new Error(`theme.json: "${key}" file not found: ${file}`);
    }
  }
  if (existsSync(join(root, 'node_modules')) || existsSync(join(root, 'package.json'))) {
    throw new Error('This looks like source code. Pack the built theme instead, such as dist/');
  }

  const files = listFiles(root)
    .map((path) => [relative(root, path).split(sep).join('/'), readFileSync(path)])
    .sort(([a], [b]) => (a < b ? -1 : 1));
  const size = files.reduce((total, [, content]) => total + content.length, 0);
  if (files.length > MAX_ENTRIES || size > MAX_BYTES) {
    throw new Error(`A theme can have at most ${MAX_ENTRIES} files and 50 MB`);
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
