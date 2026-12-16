import { generateKeyPairSync } from 'node:crypto';
import { channels } from './plan.mjs';
import { prepare } from './publish.mjs';

const { privateKey, publicKey } = generateKeyPairSync('rsa', {modulusLength:3072});
for (const channel of channels('v'+process.env.XYNC_VERSION)) {
  const pkg=prepare(channel,'packages',privateKey,publicKey);
  console.log('Verified '+pkg.title, [...pkg.files.keys()]);
}
