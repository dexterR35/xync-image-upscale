// Runs in a fresh publish job with no build scripts, executable artifacts or install steps.
import { strict as assert } from 'node:assert';
import { createPrivateKey } from 'node:crypto';
import { execFileSync } from 'node:child_process';
import { existsSync, lstatSync, readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { channels, compare, plan, repo, sha, signUpdate, publicKey, targets } from './plan.mjs';

const api = 'https://api.github.com/repos/' + repo;
const uploads = 'https://uploads.github.com/repos/' + repo;
const project = 'https://github.com/' + repo;
const git = (...args) => execFileSync('git', args, {encoding:'utf8', env:{PATH:process.env.PATH}}).trim();
const marker = '<!-- xync-release-v1 -->';

export function releaseNotes(c, changes) {
  const page = project + '/releases/download/' + c.tag + '/';
  const intro = targets(c).map(t => {
    const file = page + t.installer;
    const label = t.platform==='mac-arm64' ? 'Apple Silicon DMG (M series)' :
      t.platform==='mac-intel' ? 'Intel Mac DMG (including Radeon iMac)' : 'Windows x64 setup';
    return '**[Download ' + label + '](' + file + ')** · [SHA-256](' + file + '.sha256)';
  }).join('\n\n');
  const platform = c.prerelease ? [
    'Requires a compatible Metal GPU and enough memory for Kandinsky ImageSR 2.0. This beta is ad hoc signed and has no Apple notarization. [Mac guide](' + project + '/blob/' + c.tag + '/mac/README.md)',
    'For the first install or migration from 1.0.1 or 1.0.2, quit Xync and replace Xync Upscale.app in Applications from the matching DMG. Choose **Download models** once to install about 8.3 GB of verified weights. [Apple guidance](https://support.apple.com/en-us/102445).',
    'From Mac 1.0.3 onward, use **Check for Updates** in the app menu. Signed app updates reuse the models in Application Support. The ZIP files are for the updater.'
  ] : [
    'For Windows 10 and 11 x64 with a supported NVIDIA GPU. New installs need internet access for the private runtime and models. Windows may show an unknown publisher warning. [Windows guide](' + project + '/blob/' + c.tag + '/windows/README.md)',
    'For a first install, run the EXE. To upgrade from v1.0.1, finish your jobs and close Xync, then run the installer and select **Repair / update**. Setup reuses existing verified models.',
    'From 1.0.2 onward, use **Check for updates** in Xync. **Update now** verifies the signature and replaces only the app files, keeping your runtime, models and saved work.'
  ];
  return [intro,'## Changes',changes,'## Installation and updates',...platform,
    'Save edits and finish all jobs before restarting. The app checks for updates automatically and asks before installing.',marker].join('\n\n');
}

function changes(c) {
  const platformNote = 'release/notes/' + (c.prerelease ? 'mac-' : 'win-') + c.version + '.md';
  if (existsSync(platformNote)) return readFileSync(platformNote,'utf8').trim();
  const note = 'release/notes/' + c.version + '.md';
  if (existsSync(note)) return readFileSync(note,'utf8').trim();
  const prior = git('tag','--merged','HEAD').split('\n').flatMap(tag=>{
    if (!tag.startsWith(c.prerelease ? 'mac-v' : 'v')) return [];
    try {
      const version=plan(tag).version;
      return compare(version,c.version)<0 ? [{tag,version}] : [];
    } catch {return []}
  }).sort((a,b)=>compare(b.version,a.version))[0];
  const range = prior ? prior.tag + '..HEAD' : 'HEAD';
  const lines=git('log','--format=%s','--no-merges','-n','30',range,'--','.', c.prerelease ? ':!windows' : ':!mac');
  // Do not turn commit subjects into mentions, links or arbitrary Markdown.
  const list=lines.split('\n').filter(Boolean).map(s=>'- '+s.replace(/[^\p{L}\p{N} .,!+()_-]/gu,' ').slice(0,200));
  if (prior) list.push('[Compare all changes]('+project+'/compare/'+prior.tag+'...'+c.tag+')');
  return list.join('\n') || 'Updated desktop build.';
}

export function prepare(c, root, signingKey, verificationKey = publicKey, notes = changes(c)) {
  const files = new Map();
  for (const name of new Set(targets(c).flatMap(t=>[t.installer,t.update]))) {
    const path = root+'/'+c.folder+'/'+name;
    const info = lstatSync(path);
    const limit = (name.endsWith('.exe') ? 40 : 600)*1024*1024;
    assert(info.isFile() && info.size > 0 && info.size <= limit, 'Unexpected file or size '+name);
    assert(lstatSync(path+'.sha256').isFile());
    const bytes=readFileSync(path);
    const checksum=sha(bytes)+'  '+name;
    assert.equal(readFileSync(path+'.sha256','utf8').trim(),checksum,'Checksum mismatch '+name);
    if (name.endsWith('.exe')) assert.equal(bytes.subarray(0,2).toString(),'MZ');
    if (name.endsWith('.zip')) assert.equal(bytes.subarray(0,2).toString(),'PK');
    if (name.endsWith('.dmg')) assert.equal(bytes.subarray(-512,-508).toString(),'koly');
    files.set(name,bytes);
    files.set(name+'.sha256',Buffer.from(checksum+'\n'));
  }
  for (const t of targets(c)) files.set(t.update+'.sig',signUpdate(t,files.get(t.update),signingKey,verificationKey));
  const body=releaseNotes(c,notes);
  files.set('CHANGELOG.md',Buffer.from('# '+c.title+'\n\n'+body+'\n'));
  return {...c,body,files};
}

async function github(path, method='GET', value=null, upload=false) {
  const options = {method,redirect:'error',signal:AbortSignal.timeout(120000),headers:{
    Authorization:'Bearer '+process.env.GH_TOKEN, Accept:'application/vnd.github+json',
    'User-Agent':'Xync-Release', 'Content-Type':upload?'application/octet-stream':'application/json'
  }};
  if (value) options.body=upload?value:JSON.stringify(value);
  const result=await fetch((upload?uploads:api)+path,options);
  if (!result.ok) throw new Error(method+' '+path+' returned HTTP '+result.status+'. Re-run the workflow after checking the release.');
  return result.status===204 ? null : result.json();
}

function checkAsset(asset,name,bytes) {
  assert(asset && asset.state==='uploaded' && asset.name===name && asset.size===bytes.length &&
    asset.digest==='sha256:'+sha(bytes), 'GitHub asset verification failed for '+name);
}

export async function publish(packages, commit, call=github) {
  const releases=[];
  for(let page=1; ;page++) {
    const batch=await call('/releases?per_page=100&page='+page);
    releases.push(...batch);
    if(batch.length<100) break;
  }
  const pending=[];
  for (const pkg of packages) {
    const {tag,title,body,prerelease,files}=pkg;
    let draft=releases.find(r=>r.tag_name===tag);
    const ref=git('tag','--list',tag);
    if (ref) assert.equal(git('rev-list','-1',tag),commit,'Tag belongs to a different commit');
    if(draft && !draft.draft) {
      // A retry can follow a partial publication. Never mutate a published build.
      assert(ref && draft.prerelease===prerelease && draft.body?.includes(marker) &&
        [...files.keys()].every(name=>draft.assets.some(a=>a.name===name && a.state==='uploaded')),
        'Existing release has a different origin or is incomplete');
      console.log('Already published '+draft.html_url);
      continue;
    }
    for (const existing of releases.filter(r=>!r.draft && r.tag_name.startsWith(prerelease?'mac-v':'v'))) {
      let prior;
      try {prior=plan(existing.tag_name).version} catch {continue}
      assert(compare(pkg.version,prior)>0,'A newer version already exists for '+pkg.platform);
    }
    const meta={tag_name:tag,target_commitish:commit,name:title,body,draft:true,prerelease,make_latest:'false'};
    if(draft) {
      assert(draft.target_commitish===commit && draft.body?.includes(marker) && draft.prerelease===prerelease,
        'Refusing to overwrite an unrelated draft');
      draft=await call('/releases/'+draft.id,'PATCH',meta);
    } else draft=await call('/releases','POST',meta);
    assert(draft.draft && draft.tag_name===tag && draft.target_commitish===commit);
    for(const asset of draft.assets) {
      const file=files.get(asset.name);
      assert(file,'Unexpected file in draft');
      if(asset.state!=='uploaded'||asset.digest!=='sha256:'+sha(file)) {
        await call('/releases/assets/'+asset.id,'DELETE');
        asset.replaced=true;
      }
    }
    for(const [name,bytes] of files) {
      let remote=draft.assets.find(a=>!a.replaced && a.name===name);
      if(!remote) remote=await call('/releases/'+draft.id+'/assets?name='+encodeURIComponent(name),'POST',bytes,true);
      checkAsset(remote,name,bytes);
      console.log('Verified '+tag+' '+name+' '+sha(bytes));
    }
    const checked=await call('/releases/'+draft.id);
    assert(checked.draft && checked.assets.length===files.size && checked.target_commitish===commit);
    for(const [name,bytes] of files) checkAsset(checked.assets.find(a=>a.name===name),name,bytes);
    pending.push({id:draft.id,prerelease,tag});
  }
  // Both drafts must be complete before either is made public.
  for(const {id,prerelease,tag} of pending) {
    const live=await call('/releases/'+id,'PATCH',{draft:false,prerelease,make_latest:prerelease?'false':'true',target_commitish:commit});
    assert(live.tag_name===tag && !live.draft && live.prerelease===prerelease);
    assert.equal((await call('/commits/'+tag)).sha,commit);
    console.log('Published '+live.html_url);
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const env=process.env;
  assert(env.GITHUB_REPOSITORY===repo && env.GITHUB_EVENT_NAME==='push' && env.GITHUB_REF_TYPE==='tag');
  assert.equal(git('rev-parse','HEAD'),env.GITHUB_SHA);
  assert.equal(git('rev-list','-1',env.GITHUB_REF_NAME),env.GITHUB_SHA);
  assert(env.XYNC_UPDATE_SIGNING_KEY && env.GH_TOKEN, 'Signing environment unavailable');
  const key=createPrivateKey({key:Buffer.from(env.XYNC_UPDATE_SIGNING_KEY,'base64'),format:'der',type:'pkcs8'});
  delete env.XYNC_UPDATE_SIGNING_KEY;
  const packages=channels(env.GITHUB_REF_NAME).map(c=>prepare(c,'packages',key));
  await publish(packages,env.GITHUB_SHA);
}
