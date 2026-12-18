import { appendFileSync, readFileSync } from 'node:fs';
import { createHash, createPublicKey, sign, verify } from 'node:crypto';
import { strict as assert } from 'node:assert';
import { pathToFileURL } from 'node:url';

export const repo = 'dexterR35/xync-image-upscale';
export const product = 'Xync-Upscale-Setup-x64.exe';
export const sha = bytes => createHash('sha256').update(bytes).digest('hex');
export const publicKey = createPublicKey({
  key:readFileSync(new URL('./update-key.der', import.meta.url)), format:'der', type:'pkcs1'
});

export function plan(ref) {
  const match = /^(?:win-)?v((?:0|[1-9]\d{0,4})\.(?:0|[1-9]\d{0,4})\.(?:0|[1-9]\d{0,4}))$/.exec(ref);
  assert(match && match[0] === ref && match[1].split('.').every(n => Number(n) <= 65534),
         'Use vX.Y.Z or win-vX.Y.Z with components between 0 and 65534.');
  return {version:match[1]};
}

export function channel(ref) {
  const {version} = plan(ref);
  return {platform:'windows-x64', folder:'windows', tag:'v'+version, version,
    title:'Xync Upscale v'+version+' for Windows', installer:product, update:product};
}

export function compare(x,y) {
  const a = x.split('.').map(Number), b = y.split('.').map(Number);
  return a[0]-b[0] || a[1]-b[1] || a[2]-b[2];
}

export function statement(channel, bytes) {
  return Buffer.from(['Xync-Update-v1',channel.platform,channel.version,channel.update,
    String(bytes.length),sha(bytes),''].join('\n'),'utf8');
}

export function signUpdate(channel, bytes, key, expected = publicKey) {
  assert(key.asymmetricKeyType === 'rsa' && key.asymmetricKeyDetails.modulusLength === 3072, 'Expected RSA-3072');
  const message = statement(channel,bytes);
  const signature = sign('sha256',message,key);
  assert(signature.length === 384 && verify('sha256',message,expected,signature), 'Signing key differs from the app verification key');
  return signature;
}

// Signing is restricted to release tags in the upstream repository. An invalid
// setting must stop a Windows release instead of silently publishing it unsigned.
export function useSignPath(env) {
  if (env.GITHUB_EVENT_NAME !== 'push' || env.GITHUB_REF_TYPE !== 'tag' ||
      env.GITHUB_REPOSITORY !== repo) return false;
  assert(!env.XYNC_SIGNPATH || env.XYNC_SIGNPATH === 'required', 'Expected XYNC_SIGNPATH=required or unset');
  return env.XYNC_SIGNPATH === 'required';
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const {GITHUB_REF_TYPE, GITHUB_REF_NAME, GITHUB_OUTPUT} = process.env;
  const result = plan(GITHUB_REF_TYPE === 'tag' ? GITHUB_REF_NAME : 'v1.0.5');
  result.signpath = useSignPath(process.env);
  for (const [key,value] of Object.entries(result)) appendFileSync(GITHUB_OUTPUT, key+'='+value+'\n');
  console.log(result);
}
