import test from 'node:test';
import { strict as assert } from 'node:assert';
import { generateKeyPairSync, verify } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { channels, compare, plan, product, publicKey, signUpdate, statement } from './plan.mjs';

test('strict numeric version and separate platform routing', () => {
  for (const invalid of ['v1.2', 'v01.0.0', 'v1.0.0\n', 'release', 'mac-v1.2.3-beta', 'v1.2.65535', 'win-vx.y.z', 'v1.2.3+tag']) {
    assert.throws(() => plan(invalid));
  }
  assert.deepEqual(channels('v1.0.2').map(c=>c.tag), ['v1.0.2','mac-v1.0.2']);
  assert.deepEqual(channels('win-v1.0.3').map(c=>c.tag), ['v1.0.3']);
  assert.deepEqual(channels('mac-v1.0.3').map(c=>c.tag), ['mac-v1.0.3']);
  assert.equal(channels('mac-v1.0.3')[0].prerelease, true);
  assert(compare('1.10.0','1.9.9') > 0);
});

test('both native apps embed the same public key', () => {
  const xml=readFileSync(new URL('./update-key.xml',import.meta.url), 'utf8');
  const {n,e}=publicKey.export({format:'jwk'});
  const data = v=>Buffer.from(v,'base64url').toString('base64');
  assert.equal(xml.trim(), '<RSAKeyValue><Modulus>'+data(n)+'</Modulus><Exponent>'+data(e)+'</Exponent></RSAKeyValue>');
  assert.equal(publicKey.asymmetricKeyDetails.modulusLength,3072);
});

test('signature binds platform, version, name, size and digest', () => {
  const {privateKey,publicKey:check}=generateKeyPairSync('rsa',{modulusLength:3072});
  const [win,mac]=channels('v1.0.2');
  const file=Buffer.from('abc');
  assert.equal(statement(win,file).toString(), 'Xync-Update-v1\nwindows-x64\n1.0.2\n'+product+
    '\n3\nba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad\n');
  const sig=signUpdate(win,file,privateKey,check);
  for (const value of [mac, {...win,version:'1.0.3'}, {...win,update:'a.exe'}])
    assert(!verify('sha256',statement(value,file),check,sig));
  assert(!verify('sha256',statement(win,Buffer.from('xyz')),check,sig));
  assert.throws(()=>signUpdate(win,file,privateKey));
});
