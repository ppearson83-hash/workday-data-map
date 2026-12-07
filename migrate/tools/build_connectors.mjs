#!/usr/bin/env node
// INT-037: write migrate/connectors.json, the public list of connectors, from the packs. CI fails when it is stale
// (migrate/test/packs.test.js), so run this after changing a pack or the Business Central pipeline config.
import { writeFileSync } from 'node:fs';
import { connectorList, loadPacks, validatePack } from '../src/packs.js';

const packs = loadPacks();
const bad = packs.flatMap(({ file, pack }) => validatePack(pack).map(m => `${file}: ${m}`));
if (bad.length) { console.error(bad.join('\n')); process.exit(1); }
writeFileSync(new URL('../connectors.json', import.meta.url), JSON.stringify(connectorList(packs), null, 2) + '\n');
console.log(`wrote migrate/connectors.json (${packs.length + 1} connectors)`);
