#!/usr/bin/env node
import { cpSync, existsSync, readFileSync, writeFileSync } from 'node:fs';
import { basename, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import { CONNECTIONS, SCENARIOS, startFakeServer } from './fake-server.js';
import { checkManifest, packTheme } from './pack.js';

const TEMPLATE = fileURLToPath(new URL('../template', import.meta.url));

const HELP = `Usage: dashb-theme-sdk init <new folder>
       dashb-theme-sdk [theme folder] [options]
       dashb-theme-sdk pack [theme folder] [--out <file>]

init starts a new theme, named after the folder.

pack checks a theme (default: the current folder), zips it for installing or publishing,
and prints what a registry needs to know. Default file: <id>.zip.

Without a command, runs a fake Dashb server for developing a theme. Serves the theme if
the folder (default: the current one) has a theme.json.

  --port <number>      default 8090
  --lan                also accept other devices, such as a phone
  --scenario <name>    simulated PC
${Object.entries(SCENARIOS).map(([name, { about }]) => `      ${name.padEnd(14)} ${about}`).join('\n')}
  --connection <name>  how clients are treated
${Object.entries(CONNECTIONS).map(([name, about]) => `      ${name.padEnd(14)} ${about}`).join('\n')}

Both can also be changed while it runs, on the page it serves at /.`;

function init(folder) {
  if (!folder) {
    throw new Error('Name the new folder, for example: dashb-theme-sdk init my-theme');
  }
  if (existsSync(folder)) {
    throw new Error(`${folder} already exists`);
  }
  const id = basename(resolve(folder));
  const name = id
    .split('-')
    .map((word) => word.charAt(0).toUpperCase() + word.slice(1))
    .join(' ');
  const manifest = JSON.parse(readFileSync(join(TEMPLATE, 'theme.json'), 'utf8'));
  checkManifest({ ...manifest, id });
  cpSync(TEMPLATE, folder, { recursive: true });
  for (const file of ['theme.json', 'manifest.webmanifest', 'index.html', 'main.js']) {
    const path = join(folder, file);
    const text = readFileSync(path, 'utf8');
    writeFileSync(path, text.replaceAll('my-theme', id).replaceAll('My Theme', name));
  }
  console.log(`Created ${folder}. To try it:\n\n  npx dashb-theme-sdk ${folder}`);
}

function pack(folder, out) {
  const { manifest, zip, sha256, warnings } = packTheme(folder);
  const file = out ?? `${manifest.id}.zip`;
  writeFileSync(file, zip);
  warnings.forEach((warning) => console.warn(`warning: ${warning}`));
  console.log(`Wrote ${file} (${Math.ceil(zip.length / 1024)} KB). Registry entry, once you add its address:\n`);
  const { version, apiVersion } = manifest;
  console.log(JSON.stringify({ version, apiVersion, url: '', sha256 }, null, 2));
}

try {
  const { values, positionals } = parseArgs({
    allowPositionals: true,
    options: {
      port: { type: 'string', default: '8090' },
      lan: { type: 'boolean', default: false },
      scenario: { type: 'string' },
      connection: { type: 'string' },
      out: { type: 'string' },
      help: { type: 'boolean', short: 'h', default: false },
    },
  });
  if (values.help) {
    console.log(HELP);
    process.exit(0);
  }
  const command = positionals[0];
  if (command === 'init') {
    init(positionals[1]);
    process.exit(0);
  }
  if (command === 'pack') {
    pack(positionals[1] ?? '.', values.out);
    process.exit(0);
  }
  const folder = positionals[0] ?? '.';
  const hasTheme = existsSync(join(folder, 'theme.json'));
  if (positionals[0] && !hasTheme) {
    throw new Error(`${join(folder, 'theme.json')} not found`);
  }
  const server = await startFakeServer({
    host: values.lan ? '0.0.0.0' : '127.0.0.1',
    port: Number(values.port),
    scenario: values.scenario,
    connection: values.connection,
    themeDir: hasTheme ? folder : undefined,
    log: (message) => console.warn(`warning: ${message}`),
  });
  console.log(`Controls:  ${server.origin}/`);
  console.log(hasTheme ? `Theme:     ${server.themeUrl}` : 'No theme.json here, so only the data is served.');
  console.log(`WebSocket: ${server.wsUrl}`);
} catch (error) {
  console.error(`error: ${error.message}`);
  process.exit(1);
}
