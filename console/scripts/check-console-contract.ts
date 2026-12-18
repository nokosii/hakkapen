import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { checkConsoleContract } from './console-contract';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const errors = checkConsoleContract(root);
if (errors.length) {
	console.error(`Console contract failed (${errors.length}):\n` + errors.map((e) => `  - ${e}`).join('\n'));
	process.exit(1);
}
console.log('Console contract passed.');
