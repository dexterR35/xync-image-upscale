import test from 'node:test';
import { strict as assert } from 'node:assert';
import { generateKeyPairSync, verify } from 'node:crypto';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { channel, compare, plan, product, publicKey, repo, sha, signUpdate, statement, useSignPath } from './plan.mjs';
import { prepare, publish, releaseNotes } from './publish.mjs';

test('SignPath runs only on enabled Windows release pushes from this repository', () => {
  const env = { GITHUB_REPOSITORY: repo, GITHUB_EVENT_NAME: 'push', GITHUB_REF_TYPE: 'tag' };
  assert.equal(useSignPath(env), false);
  env.XYNC_SIGNPATH = 'required';
  assert.equal(useSignPath(env), true);
  for (const change of [{GITHUB_EVENT_NAME:'pull_request'}, {GITHUB_EVENT_NAME:'workflow_dispatch'},
    {GITHUB_REF_TYPE:'branch'}, {GITHUB_REPOSITORY:'other/fork'}]) {
    assert.equal(useSignPath({...env,...change}), false);
  }
  assert.throws(() => useSignPath({...env,XYNC_SIGNPATH:'typo'}));
});

test('Windows release links to matching source, license and policies', () => {
  const c = channel('v1.0.5');
  const body = releaseNotes(c, 'Local test');
  assert(body.includes('/tree/' + c.tag + ')'));
  assert(body.includes('/releases/download/v1.0.5/' + product + ')'));
  assert.doesNotMatch(body, /\.dmg|Mac beta/i);
  for (const page of ['LICENSE','docs/CODE-SIGNING.md','docs/PRIVACY.md','docs/MODEL-LICENSES.md']) {
    assert(body.includes('/blob/' + c.tag + '/' + page + ')'));
    assert(readFileSync(new URL('../' + page,import.meta.url)).length > 0);
  }
});

test('strict numeric versions and Windows-only routing', () => {
  for (const invalid of ['v1.2', 'v01.0.0', 'v1.0.0\n', 'release', 'mac-v1.0.5', 'mac-v1.2.3-beta',
                         'v1.2.65535', 'win-vx.y.z', 'v1.2.3+tag']) {
    assert.throws(() => plan(invalid));
  }
  const win = channel('v1.0.5');
  assert.deepEqual(channel('win-v1.0.5'), win);
  assert.equal(win.tag, 'v1.0.5');
  assert.equal(win.platform, 'windows-x64');
  assert.equal(win.installer, product);
  assert.equal(win.update, product);
  assert(compare('1.10.0','1.9.9') > 0);
});

test('Windows updater key matches the release verification key', () => {
  const xml=readFileSync(new URL('./update-key.xml',import.meta.url), 'utf8');
  const {n,e}=publicKey.export({format:'jwk'});
  const data = v=>Buffer.from(v,'base64url').toString('base64');
  assert.equal(xml.trim(), '<RSAKeyValue><Modulus>'+data(n)+'</Modulus><Exponent>'+data(e)+'</Exponent></RSAKeyValue>');
  assert.equal(publicKey.asymmetricKeyDetails.modulusLength,3072);
});

test('signature binds platform, version, name, size and digest', () => {
  const {privateKey,publicKey:check}=generateKeyPairSync('rsa',{modulusLength:3072});
  const win=channel('v1.0.2');
  const file=Buffer.from('abc');
  assert.equal(statement(win,file).toString(), 'Xync-Update-v1\nwindows-x64\n1.0.2\n'+product+
    '\n3\nba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad\n');
  const sig=signUpdate(win,file,privateKey,check);
  for (const value of [{...win,platform:'other'}, {...win,version:'1.0.3'}, {...win,update:'a.exe'}])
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
      const release={...value,id:releases.length+1,assets:[],html_url:'https://example.test/'+value.tag_name};
      releases.push(release);
      return structuredClone(release);
    }
    const release=releases.find(r=>path.split('/')[2]===String(r.id));
    assert(release);
    if (upload) {
      assert(release.draft);
      const name=decodeURIComponent(path.split('name=')[1]);
      const digest=corrupt && name===product ? 'bad' : sha(value);
      const asset={name,state:'uploaded',size:value.length,digest:'sha256:'+digest};
      release.assets.push(asset);
      return {...asset};
    }
    if (method==='PATCH') {
      Object.assign(release,value);
      if (!value.draft) {
        assert.equal(release.prerelease, false);
        assert.equal(release.assets.length, 4);
        live.push([release.tag_name,release.make_latest]);
      }
    } else assert.equal(method,'GET');
    return structuredClone(release);
  }
  return {call,live};
}

test('publish only a verified Windows installer, checksum, signature and changelog', async t=>{
  const root=mkdtempSync(join(tmpdir(),'xync-release-'));
  t.after(()=>rmSync(root,{recursive:true,force:true}));
  const {privateKey,publicKey:check}=generateKeyPairSync('rsa',{modulusLength:3072});
  const win = channel('v64210.15.2');
  const dir = join(root,win.folder);
  mkdirSync(dir);
  const writeSetup = data => {
    writeFileSync(join(dir,product),data);
    writeFileSync(join(dir,product+'.sha256'),sha(data)+'  '+product+'\r\n');
  };
  writeSetup(Buffer.from('PK-Xync'));
  assert.throws(()=>prepare(win,root,privateKey,check,'Changes'),/Invalid Windows installer/);
  writeSetup(Buffer.from('MZ-Xync'));
  const pkg=prepare(win,root,privateKey,check,'Changes');
  assert.deepEqual([...pkg.files.keys()], [product, product+'.sha256', product+'.sig', 'CHANGELOG.md']);
  assert(verify('sha256',statement(win,pkg.files.get(product)),check,pkg.files.get(product+'.sig')));
  writeFileSync(join(dir,product),'altered');
  assert.throws(()=>prepare(win,root,privateKey,check,'Changes'),/Checksum mismatch/);
  const commit='a'.repeat(40);
  const historical={tag_name:'mac-v64210.16.0',draft:false,prerelease:true};
  const ok=mockGitHub(commit,false,[historical]);
  await publish(pkg,commit,ok.call);
  assert.deepEqual(ok.live,[[win.tag,'true']]);
  const bad=mockGitHub(commit,true);
  await assert.rejects(publish(pkg,commit,bad.call),/asset verification failed/);
  assert.deepEqual(bad.live,[]);
  const newer=mockGitHub(commit,false,[{tag_name:'v64210.16.0',draft:false}]);
  await assert.rejects(publish(pkg,commit,newer.call),/newer version/);
  const foreign=mockGitHub(commit,false,[{tag_name:win.tag,draft:true,target_commitish:'other'}]);
  await assert.rejects(publish(pkg,commit,foreign.call),/unrelated draft/);
});
