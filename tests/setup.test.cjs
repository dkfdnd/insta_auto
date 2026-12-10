const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const {parseHTML}=require(process.env.HOTPOST_TEST_DOM || '../remotion/node_modules/linkedom');
const code=fs.readFileSync(path.join(__dirname,'../web/setup.js'),'utf8');
const onboardingCode=fs.readFileSync(path.join(__dirname,'../web/onboarding.js'),'utf8');
const html=fs.readFileSync(path.join(__dirname,'../web/setup.html'),'utf8');
const tick=()=>new Promise(resolve=>setImmediate(resolve));
const values={publication_accounts:['first','second'],discovery_account:'reader',storefront_url:'https://influencers.coupang.com/s/test',collection:'Test'};
function harness(error,config={}){
  const {document,window}=parseHTML(html),puts=[];
  const form=document.getElementById('setup-form');
  Object.defineProperty(form,'elements',{value:{namedItem:name=>form.querySelector(`[name="${name}"]`)}});
  window.HTMLElement.prototype.focus=function(){};
  window.HotpostDisplay={theme:()=>{}};
  if(config.wizard){
    window.localStorage=config.storage||memoryStorage();
    vm.runInNewContext(onboardingCode,{document,window});
  }
  vm.runInNewContext(code,{document,window,fetch:async(url,options={})=>{
    if(config.loadError&&!options.method)throw new Error('설정을 불러오지 못했어요.');
    if(options.method==='PUT'){
      puts.push(JSON.parse(options.body));
      if(config.waitForSave)await config.waitForSave;
      if(config.saveCredential&&url.endsWith('/littly-credential')){
        const message=config.saveCredential(puts.at(-1));
        return {ok:!message,json:async()=>message?{error:message}:{stored:true}};
      }
    }
    const failed=options.method==='PUT'&&error;
    return {ok:!failed,json:async()=>failed?{error}:{revision:(config.revision||0)+puts.length,draft_scope:config.noScope?undefined:'fixture-install',can_save:config.canSave!==false,configured:config.configured!==false,values:(options.method==='PUT'&&config.savedValues)||config.values||values,littly_password_status:config.passwordStatus}};
  }});
  return {document,window,form,puts};
}
function memoryStorage(){
  const data=new Map();return {getItem:k=>data.get(k)||null,setItem:(k,v)=>data.set(k,v),removeItem:k=>data.delete(k),data};
}
function add(h,name,enter=false){
  const input=h.document.getElementById('publication-account');input.value=name;
  if(enter){const event=new h.window.Event('keydown',{cancelable:true});event.key='Enter';input.dispatchEvent(event);}
  else h.document.getElementById('account-add').click();
}
const rows=h=>[...h.document.querySelectorAll('.setup-login-row')];
const submit=h=>h.form.dispatchEvent(new h.window.Event('submit',{cancelable:true}));
const remove=(h,name)=>h.document.querySelector(`[data-account="${name}"] button`).click();
function chooseMethod(h,row,provider){
  const select=row.querySelector('select');
  select.querySelector(`option[value="${provider}"]`).selected=true;
  select.dispatchEvent(new h.window.Event('change',{bubbles:true}));
}

test('adding and removing accounts preserves existing login hints and excludes removed routes from saves',async()=>{
  const logins={first:{provider:'google',account_hint:'first@example.test'},second:{provider:'kakao',account_hint:'saved Kakao'}};
  const h=harness('잠시 후 다시 시도해 주세요.',{values:{...values,littly_logins:logins}});await tick();
  assert.equal(rows(h).length,2);
  assert.equal(rows(h)[0].querySelector('select').value,'google');
  rows(h)[1].querySelector('input').value='other saved Kakao';
  add(h,'@NEW.brand',true);
  assert.equal(rows(h).length,3);
  assert.equal(rows(h)[1].querySelector('input').value,'other saved Kakao');
  assert.equal(rows(h)[2].querySelector('select').value,'email');
  chooseMethod(h,rows(h)[2],'kakao');
  rows(h)[2].querySelector('input').value='saved Kakao 2';
  submit(h);await tick();
  assert.deepEqual(h.puts[0].values.publication_accounts,['first','second','new.brand']);
  assert.deepEqual(h.puts[0].values.littly_logins,{first:logins.first,second:{provider:'kakao',account_hint:'other saved Kakao'},'new.brand':{provider:'kakao',account_hint:'saved Kakao 2'}});
  assert.equal(h.document.getElementById('setup-save-status').textContent,'잠시 후 다시 시도해 주세요.');
  remove(h,'first');submit(h);await tick();
  assert.equal(h.puts[1].values.littly_logins.first,undefined);
  assert.equal(h.puts[1].values.littly_logins.second.account_hint,'other saved Kakao');
  assert.deepEqual(h.puts[1].values.publication_accounts,['second','new.brand']);
});

test('blank login hints do not block account registration and Kakao needs no password',async()=>{
  const h=harness(null);await tick();submit(h);await tick();
  assert.deepEqual(h.puts[0].values.littly_logins,{});
  chooseMethod(h,rows(h)[0],'kakao');
  rows(h)[0].querySelector('input').value='saved Kakao';
  submit(h);await tick();
  assert.deepEqual(h.puts[1].values.littly_logins,{first:{provider:'kakao',account_hint:'saved Kakao'}});
  assert.equal(rows(h)[0].querySelector('input[type="password"]').disabled,true);
});

test('duplicates, comma lists, invalid names and more than ten accounts are rejected',async()=>{
  const h=harness(null);await tick();
  for(const name of ['@FIRST','a,b','invalid name','a'.repeat(31),'']){
    add(h,name);assert.equal(rows(h).length,2);assert.ok(h.document.getElementById('account-add-status').classList.contains('is-error'));
  }
  for(let i=0;i<8;i++)add(h,'brand'+i);
  add(h,'overflow');assert.equal(rows(h).length,10);
});

test('empty lists and pending unregistered input cannot be silently saved',async()=>{
  const h=harness(null);await tick();
  h.document.getElementById('publication-account').value='pending';submit(h);await tick();assert.equal(h.puts.length,0);
  h.document.getElementById('publication-account').value='';remove(h,'first');remove(h,'second');submit(h);await tick();
  assert.equal(h.puts.length,0);assert.ok(h.document.querySelector('.setup-account-empty'));
  add(h,'restored');submit(h);await tick();assert.deepEqual(h.puts[0].values.publication_accounts,['restored']);
});

test('preview and load failure keep every mutation control disabled',async()=>{
  for(const config of [{canSave:false},{loadError:true}]){
    const h=harness(null,config);await tick();
    assert.ok([...h.form.querySelectorAll('input,select,button')].every(e=>e.disabled));
    add(h,'new.brand');submit(h);await tick();assert.equal(h.puts.length,0);
  }
});

test('an in-flight save freezes account edits and ignores repeated submission',async()=>{
  let release;const waiting=new Promise(resolve=>release=resolve);
  const h=harness(null,{waitForSave:waiting});await tick();submit(h);await tick();
  assert.ok([...h.form.querySelectorAll('input,select,button')].every(e=>e.disabled));
  submit(h);await tick();assert.equal(h.puts.length,1);
  release();await tick();assert.equal(h.document.getElementById('account-add').disabled,false);
});

for(const error of [null,'상품 확인 대기·실행 기록이 있어요. 현재 연결 정보를 유지해 주세요.']){
  test(error?'save rejection is visible beside button and preserves edits':'save success clears after a subsequent edit',async()=>{
    const h=harness(error);await tick();remove(h,'second');add(h,'reader');submit(h);await tick();
    assert.deepEqual(h.puts[0].values.publication_accounts,['first','reader']);
    const bottom=h.document.getElementById('setup-save-status');
    assert.equal(bottom.textContent,h.document.getElementById('setup-status').textContent);
    assert.ok(bottom.textContent.includes(error||'저장 완료'));
    assert.equal(bottom.classList.contains('is-error'),Boolean(error));
    assert.equal(h.document.getElementById('setup-save').disabled,false);
    assert.equal(h.document.getElementById('setup-done').hidden,Boolean(error));
    add(h,'next.brand');assert.equal(h.document.getElementById('setup-done').hidden,true);
  });
}

const storageKey='hotpost.onboarding.v1.fixture-install';
const go=(h,id)=>h.document.querySelector(`[data-target="${id}"]`).click();
const current=h=>h.document.querySelector('[data-step]:not([hidden])').dataset.step;
const input=(h,element,value)=>{element.value=value;element.dispatchEvent(new h.window.Event('input',{bubbles:true}));};

test('onboarding restores unsaved inputs, pending account, chosen path and exact step without saving settings',async()=>{
  const storage=memoryStorage(),h=harness(null,{wizard:true,storage});await tick();
  const upload=h.document.querySelector('[name="onboarding_mode"][value="upload"]');upload.checked=true;
  upload.dispatchEvent(new h.window.Event('change',{bubbles:true}));
  assert.equal(h.document.querySelectorAll('[data-target]').length,8);
  assert.equal(h.document.querySelector('[data-target="production"]'),null);
  go(h,'accounts');add(h,'new.brand');input(h,h.document.getElementById('publication-account'),'unfinished');
  input(h,h.form.elements.namedItem('discovery_account'),'new.reader');
  go(h,'phone');
  const phone=h.document.querySelector('[data-check="phone"]');phone.checked=true;phone.dispatchEvent(new h.window.Event('change',{bubbles:true}));
  assert.equal(h.puts.length,0);
  const resumed=harness(null,{wizard:true,storage});await tick();
  assert.equal(current(resumed),'phone');assert.equal(resumed.document.querySelectorAll('[data-target]').length,8);
  assert.equal(resumed.document.getElementById('publication-account').value,'unfinished');
  assert.equal(resumed.form.elements.namedItem('discovery_account').value,'new.reader');
  assert.equal(rows(resumed).length,3);assert.equal(resumed.document.querySelector('[data-check="phone"]').checked,true);
  assert.equal(resumed.document.getElementById('onboarding-resume').hidden,false);
});

test('passwords never enter browser drafts and must be reentered after leaving',async()=>{
  const storage=memoryStorage(),h=harness(null,{wizard:true,storage});await tick();go(h,'connections');
  input(h,rows(h)[0].querySelector('input'),'owner@example.test');
  input(h,rows(h)[0].querySelector('input[type="password"]'),'never-store-this');
  const raw=storage.getItem(storageKey);assert.ok(!raw.includes('never-store-this'));assert.ok(!raw.includes('password'));
  const resumed=harness(null,{wizard:true,storage});await tick();
  assert.equal(rows(resumed)[0].querySelector('input[type="password"]').value,'');
  submit(resumed);await tick();assert.equal(resumed.puts.length,0);
  assert.match(resumed.document.getElementById('setup-status').textContent,/비밀번호/);
});

test('a saved password is shown only for the matching email and can be replaced',async()=>{
  const initial={...values,littly_logins:{first:{provider:'email',account_hint:'first@example.test'}}};
  const h=harness(null,{wizard:true,values:initial,passwordStatus:{first:true},saveCredential:()=>null});
  await tick();go(h,'connections');
  const row=rows(h)[0],panel=row.querySelector('[data-direct-password]');
  assert.match(row.textContent,/비밀번호 저장됨/);assert.equal(panel.hidden,true);
  input(h,row.querySelector('input'),'other@example.test');
  assert.equal(panel.hidden,false);assert.match(row.textContent,/비밀번호 미저장/);
  input(h,row.querySelector('input'),'first@example.test');
  assert.equal(panel.hidden,true);
  row.querySelector('.setup-password-actions button').click();assert.equal(panel.hidden,false);
  const password=panel.querySelector('input');input(h,password,'replacement-fixture');
  panel.querySelector('button').click();assert.equal(password.type,'text');
  assert.ok(!h.window.localStorage.getItem(storageKey).includes('replacement-fixture'));
  submit(h);await tick();
  assert.equal(h.puts[1].password,'replacement-fixture');
  assert.equal(rows(h)[0].querySelector('[data-direct-password]').hidden,true);
  assert.equal(rows(h)[0].querySelector('[data-direct-password] input').value,'');
});

test('a partial password save reports the account and retries only the failed password',async()=>{
  const initial={...values,littly_logins:{first:{provider:'email',account_hint:'first@example.test'},second:{provider:'email',account_hint:'second@example.test'}}};
  let shouldFail=true;
  const h=harness(null,{values:initial,passwordStatus:{first:false,second:false},saveCredential:({account})=>{
    if(account==='second'&&shouldFail){shouldFail=false;return '다시 시도해 주세요.';}
    return null;
  }});await tick();
  rows(h).forEach(row=>input(h,row.querySelector('[data-direct-password] input'),'fixture'));
  submit(h);await tick();
  assert.match(rows(h)[0].textContent,/비밀번호 저장됨/);
  assert.match(rows(h)[1].querySelector('[role="status"]').textContent,/비밀번호를 저장하지 못했어요/);
  assert.equal(rows(h)[1].querySelector('[data-direct-password] input').value,'fixture');
  submit(h);await tick();
  assert.deepEqual(h.puts.filter(put=>put.password).map(put=>put.account),['first','second','second']);
  assert.match(rows(h)[1].textContent,/비밀번호 저장됨/);
  assert.equal(rows(h)[1].querySelector('[role="status"]').textContent,'');
});

test('stale draft cannot replace newer server settings; explicit discard restores saved values',async()=>{
  const storage=memoryStorage(),h=harness(null,{wizard:true,storage});await tick();add(h,'old.draft');go(h,'phone');
  const newer=harness(null,{wizard:true,storage,revision:4,values:{...values,collection:'New collection'}});await tick();
  assert.equal(rows(newer).length,2);assert.equal(newer.form.elements.namedItem('collection').value,'New collection');
  assert.match(newer.document.getElementById('resume-message').textContent,/다른 화면/);
  assert.equal(JSON.parse(storage.getItem(storageKey)).revision,0);
  newer.document.getElementById('resume-discard').click();
  assert.equal(JSON.parse(storage.getItem(storageKey)).revision,4);assert.equal(rows(newer).length,2);
});

test('read-only preview neither reads nor writes a local draft and still navigates the guide',async()=>{
  const storage={getItem(){throw Error('must not read');},setItem(){throw Error('must not write');}};
  const h=harness(null,{wizard:true,storage,canSave:false});await tick();go(h,'phone');
  assert.equal(current(h),'phone');assert.equal(h.document.getElementById('onboarding-resume').hidden,true);
  assert.ok([...h.form.querySelectorAll('input,select,button')].every(e=>e.disabled));
  assert.equal(h.puts.length,0);
});

test('corrupt or unavailable browser storage is visible without disabling account settings',async()=>{
  const storage=memoryStorage();storage.setItem(storageKey,'{broken');
  const h=harness(null,{wizard:true,storage});await tick();
  assert.match(h.document.getElementById('resume-message').textContent,/읽지 못/);
  h.document.getElementById('resume-discard').click();add(h,'works');assert.equal(rows(h).length,3);
  const unavailable={getItem:()=>null,setItem(){throw Error('quota');},removeItem(){}};
  const blocked=harness(null,{wizard:true,storage:unavailable});await tick();go(blocked,'connections');
  assert.match(blocked.document.getElementById('onboarding-save-status').textContent,/사용할 수 없/);
  submit(blocked);await tick();assert.equal(blocked.puts.length,1);
});

test('guide completion requires applied settings; navigation never activates automation',async()=>{
  const h=harness(null,{wizard:true,configured:false});await tick();go(h,'finish');h.document.getElementById('onboarding-finish').click();
  assert.match(h.document.getElementById('onboarding-finish-status').textContent,/먼저/);
  assert.equal(h.puts.length,0);go(h,'connections');submit(h);await tick();
  go(h,'finish');h.document.getElementById('onboarding-finish').click();
  assert.match(h.document.getElementById('onboarding-finish-status').textContent,/자동화는 아직/);
  assert.equal(h.puts.length,1);
});

test('editing a confirmation immediately clears the completed message',async()=>{
  const h=harness(null,{wizard:true});await tick();
  go(h,'finish');h.document.getElementById('onboarding-finish').click();
  const status=h.document.getElementById('onboarding-finish-status');
  assert.match(status.textContent,/안내를 마쳤어요/);
  go(h,'phone');
  const phone=h.document.querySelector('[data-check="phone"]');
  phone.checked=true;phone.dispatchEvent(new h.window.Event('change',{bubbles:true}));
  go(h,'finish');assert.equal(status.textContent,'');
});

test('normalized saved settings remain saved when the guide is reopened',async()=>{
  const storage=memoryStorage(),initial={...values,discovery_account:''},normalized={...values,discovery_account:'first'};
  const h=harness(null,{wizard:true,storage,values:initial,savedValues:normalized});await tick();
  go(h,'connections');submit(h);await tick();
  assert.equal(h.form.elements.namedItem('discovery_account').value,'first');
  const resumed=harness(null,{wizard:true,storage,revision:1,values:normalized});await tick();go(resumed,'finish');
  assert.match(resumed.document.getElementById('onboarding-summary').textContent,/정보: 저장됨/);
});

test('conflicting tabs protect subsequent unsaved changes on exit',async()=>{
  const storage=memoryStorage(),h=harness(null,{wizard:true,storage});await tick();
  const event=new h.window.Event('storage');event.key=storageKey;h.window.dispatchEvent(event);
  go(h,'accounts');input(h,h.form.elements.namedItem('discovery_account'),'unsaved.reader');
  const leave=new h.window.Event('beforeunload',{cancelable:true});h.window.dispatchEvent(leave);
  assert.equal(leave.defaultPrevented,true);
  assert.notEqual(JSON.parse(storage.getItem(storageKey)).values.discovery_account,'unsaved.reader');
});

test('changing identity invalidates old personal confirmations and an old server never claims persistence',async()=>{
  const h=harness(null,{wizard:true});await tick();
  for(const key of ['browser','connections','phone'])h.document.querySelector(`[data-check="${key}"]`).checked=true;
  go(h,'accounts');add(h,'another.brand');
  for(const key of ['browser','connections','phone'])assert.equal(h.document.querySelector(`[data-check="${key}"]`).checked,false);
  const old=harness(null,{wizard:true,noScope:true});await tick();
  assert.match(old.document.getElementById('onboarding-save-status').textContent,/아직 적용되지/);
});
