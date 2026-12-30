// Writes src/app/core/api/schema.d.ts from the server's own description of its API. Run: npm run gen:api
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import openapiTS, { astToString } from 'openapi-typescript';

const client = path.resolve(import.meta.dirname, '..');
const describe = `import json
from facet_merge.server import create_app
print(json.dumps(create_app(None, "", "", 0, set()).openapi()))`;
const schema = JSON.parse(execFileSync('uv', ['run', '--quiet', 'python', '-c', describe],
  { cwd: path.dirname(client), encoding: 'utf8' }));
const header = '// Written by npm run gen:api. Do not edit.\n\n';
const out = path.join(client, 'src/app/core/api/schema.d.ts');
fs.mkdirSync(path.dirname(out), { recursive: true });
fs.writeFileSync(out, header + astToString(await openapiTS(schema)));
