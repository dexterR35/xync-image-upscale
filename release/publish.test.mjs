import test from 'node:test';
import { strict as assert } from 'node:assert';
import { generateKeyPairSync, verify } from 'node:crypto';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { channels, compare, plan, product, publicKey, sha, signUpdate, statement } from './plan.mjs';
import { prepare, publish } from './publish.mjs';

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

// Keep the mock independent of both GitHub credentials and the production key.
function mockGitHub(commit, corrupt=false, releases=[]) {
  const live=[];
  async function call(path, method='GET', value, upload=false) {
    if (path.startsWith('/releases?')) return structuredClone(releases);
    if (path.startsWith('/commits/')) return {sha:commit};
    if (path==='/releases' && method==='POST') {
      assert(value.draft && value.target_commitish === commit);
      const release={...value,id:releases.length+1,assets:[]};
      releases.push(release);
      return structuredClone(release);
    }
    const release=releases.find(r=>path.split('/')[2]===String(r.id));
    assert(release);
    if (upload) {
      assert(release.draft);
      const name=decodeURIComponent(path.split('name=')[1]);
      const digest=corrupt && name.endsWith('.zip') ? 'bad' : sha(value);
      const asset={name,state:'uploaded',size:value.length,digest:'sha256:'+digest};
      release.assets.push(asset);
      return {...asset};
    }
    if (method==='PATCH') {
      Object.assign(release,value);
      if (!value.draft) {
        assert(releases.every(r=>r.assets.length===(r.prerelease ? 11 : 4)));
        live.push([release.tag_name,release.make_latest]);
      }
    } else assert.equal(method,'GET');
    return structuredClone(release);
  }
  return {call,live};
}

test('only publish once both drafts have verified assets, leaving Windows latest', async t=>{
  const root=mkdtempSync(join(tmpdir(),'xync-release-'));
  t.after(()=>rmSync(root,{recursive:true,force:true}));
  const {privateKey,publicKey:check}=generateKeyPairSync('rsa',{modulusLength:3072});
  const targets=channels('v64210.15.2');
  const packages=targets.map(c=>{
    const dir=join(root,c.folder);
    mkdirSync(dir);
    for (const name of new Set([c,...(c.additional||[])].flatMap(t=>[t.installer,t.update]))) {
      const data=name.endsWith('.dmg')?Buffer.concat([Buffer.from('koly'),Buffer.alloc(508)])
        :Buffer.from(name.endsWith('.zip')?'PK-Xync':'MZ-Xync');
      writeFileSync(join(dir,name),data);
      writeFileSync(join(dir,name+'.sha256'),sha(data)+'  '+name+'\r\n');
    }
    const pkg=prepare(c,root,privateKey,check,'Changes');
    assert(verify('sha256',statement(c,pkg.files.get(c.update)),check,pkg.files.get(c.update+'.sig')));
    if(c.prerelease) {
      const [arm]=c.additional;
      assert.equal(arm.platform,'mac-arm64');
      assert(verify('sha256',statement(arm,pkg.files.get(arm.update)),check,pkg.files.get(arm.update+'.sig')));
      assert(!verify('sha256',statement(arm,pkg.files.get(arm.update)),check,pkg.files.get(c.update+'.sig')));
    }
    writeFileSync(join(dir,c.update),'altered');
    assert.throws(()=>prepare(c,root,privateKey,check,'Changes'),/Checksum mismatch/);
    return pkg;
  });
  const commit='a'.repeat(40);
  const ok=mockGitHub(commit);
  await publish(packages,commit,ok.call);
  assert.deepEqual(ok.live,[[targets[0].tag,'true'],[targets[1].tag,'false']]);
  const bad=mockGitHub(commit,true);
  await assert.rejects(publish(packages,commit,bad.call),/asset verification failed/);
  assert.deepEqual(bad.live,[]);
  const newer=mockGitHub(commit,false,[{tag_name:'v64210.16.0',draft:false}]);
  await assert.rejects(publish(packages,commit,newer.call),/newer version/);
  const foreign=mockGitHub(commit,false,[{tag_name:targets[0].tag,draft:true,target_commitish:'other'}]);
  await assert.rejects(publish(packages,commit,foreign.call),/unrelated draft/);
});
