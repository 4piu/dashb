// The rules for theme.json, the same as in dashb/theme.py. test/manifest-cases.json checks both.

import { readFileSync } from 'node:fs';
import { join } from 'node:path';

const API_VERSION = 1;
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
    // null is not the same as leaving the field out, here and in Dashb.
    const value = manifest[key] === undefined ? '' : manifest[key];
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
    const names = metrics[key] === undefined ? [] : metrics[key];
    if (!Array.isArray(names) || !names.every((n) => typeof n === 'string' && METRIC.test(n))) {
      fail(`"metrics.${key}" must be a list of metric names, with "*" only at the end`);
    }
  }
}

/** Read and check the theme.json in a folder. */
export function readManifest(folder) {
  let manifest;
  try {
    // Notepad may add a byte order mark.
    manifest = JSON.parse(readFileSync(join(folder, 'theme.json'), 'utf8').replace(/^\uFEFF/, ''));
  } catch (error) {
    throw new Error(`theme.json can't be read: ${error.message}`);
  }
  checkManifest(manifest);
  // Dashb ignores spaces around text, so a registry must not get them either.
  return Object.fromEntries(
    Object.entries(manifest).map(([key, value]) => [
      key,
      typeof value === 'string' ? value.trim() : value,
    ]),
  );
}
