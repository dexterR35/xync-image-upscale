import { generateKeyPairSync } from 'node:crypto';
import { channel } from './plan.mjs';
import { prepare } from './publish.mjs';

const { privateKey, publicKey } = generateKeyPairSync('rsa', {modulusLength:3072});
const ref = process.env.GITHUB_REF_TYPE === 'tag' ? process.env.GITHUB_REF_NAME : 'v'+process.env.XYNC_VERSION;
const pkg = prepare(channel(ref), 'packages', privateKey, publicKey);
console.log('Verified '+pkg.title, [...pkg.files.keys()]);
