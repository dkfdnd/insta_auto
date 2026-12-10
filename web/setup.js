(async function () {
  'use strict';
  const form=document.getElementById('setup-form'),status=document.getElementById('setup-status');
  const save=document.getElementById('setup-save'),done=document.getElementById('setup-done');
  const saveStatus=document.getElementById('setup-save-status');
  const loginRows=document.getElementById('littly-login-rows');
  const accountInput=document.getElementById('publication-account'),add=document.getElementById('account-add');
  const accountStatus=document.getElementById('account-add-status');
  window.HotpostDisplay.theme(document.getElementById('theme-toggle'));
  let revision=0,canSave=false,saving=false,onboarding=null,savedValues=null;
  let accounts=[];
  const loginHints=Object.create(null), passwordDrafts=new Map();
  const passwordStatuses=new Map(), passwordErrors=new Map(), passwordEdits=new Set();
  let savedLogins={};
  const canonical=value=>value.trim().replace(/^@/,'').toLowerCase();
  const passwordInput=row=>row.querySelector('[data-direct-password] input');
  function notice(text,error=false){
    for(const target of [status,saveStatus]){
      target.textContent=text;target.classList.toggle('is-error',error);
    }
  }
  function accountNotice(text,error=false){
    accountStatus.textContent=text;accountStatus.classList.toggle('is-error',error);
  }
  function controls(){
    form.querySelectorAll('input,select,button').forEach(control=>control.disabled=!canSave||saving||Boolean(control.closest('[data-direct-password][hidden]')));
    onboarding?.lock(saving);
  }
  function changed(){
    done.hidden=true;notice('변경한 등록 내용을 확인하고 아래에서 연결 정보를 저장해 주세요.');
    onboarding?.changed();
  }
  function rememberLogins(){
    loginRows.querySelectorAll('[data-account]').forEach(row=>{
      loginHints[row.dataset.account]={provider:row.querySelector('select').value,
        account_hint:row.querySelector('input').value.trim()};
      const password=passwordInput(row);
      if(loginHints[row.dataset.account].provider==='email'&&password?.value)
        passwordDrafts.set(row.dataset.account,password.value);
      else passwordDrafts.delete(row.dataset.account);
    });
  }
  function renderAccounts(){
    rememberLogins();loginRows.replaceChildren();
    document.getElementById('account-count').textContent=accounts.length+'개';
    const summary=document.getElementById('account-summary');
    if(summary){
      summary.replaceChildren();
      accounts.forEach((account,index)=>{
        const chip=document.createElement('div');chip.className='account-chip';
        const label=document.createElement('span');label.textContent='@'+account+(index===0?' · 기본 게시 계정':'');
        const remove=document.createElement('button');remove.type='button';remove.className='btn ghost';
        remove.textContent='삭제';remove.setAttribute('aria-label','@'+account+' 목록에서 삭제');
        remove.addEventListener('click',()=>loginRows.querySelector(`[data-account="${account}"] button`).click());
        chip.append(label,remove);summary.append(chip);
      });
      if(!accounts.length)summary.textContent='아직 등록한 게시 계정이 없어요.';
    }
    if(!accounts.length){
      const empty=document.createElement('p');empty.className='setup-account-empty';
      empty.textContent='아직 등록한 계정이 없어요. 위에서 게시용 인스타 계정을 추가해 주세요.';
      loginRows.append(empty);
    }
    for(const [index,account] of accounts.entries()){
      const hint=loginHints[account]||{provider:'email',account_hint:''};
      const row=document.createElement('fieldset');row.className='setup-login-row';row.dataset.account=account;
      const legend=document.createElement('legend');legend.textContent='@'+account;row.append(legend);
      const header=document.createElement('div');header.className='setup-account-actions';
      const detail=document.createElement('span');detail.textContent=index===0?'기본 게시 계정':'게시 계정';
      const remove=document.createElement('button');remove.type='button';remove.className='btn ghost setup-account-remove';
      remove.textContent='삭제';remove.setAttribute('aria-label','@'+account+' 등록 삭제');
      remove.addEventListener('click',()=>{
        if(!canSave||saving)return;
        accounts=accounts.filter(value=>value!==account);
        passwordInput(row).value='';passwordDrafts.delete(account);passwordEdits.delete(account);passwordErrors.delete(account);
        renderAccounts();changed();
        accountNotice('@'+account+'을 목록에서 뺐어요. 연결 정보 저장 후 반영돼요.');accountInput.focus();
      });
      header.append(detail,remove);row.append(header);
      const fields=document.createElement('div');fields.className='setup-login-fields';
      const methodLabel=document.createElement('label');methodLabel.textContent='리틀리 로그인 방식';
      const select=document.createElement('select');select.setAttribute('aria-label','@'+account+' 리틀리 로그인 방식');
      const methods=[['email','리틀리 이메일로 로그인'],['kakao','카카오로 로그인'],['','아직 지정하지 않음']];
      if(hint.provider==='chrome'||hint.provider==='google'){
        methods.unshift([hint.provider,hint.provider==='chrome'?'Chrome 자동완성 (기존)':'Google 간편로그인 (기존)']);
      }
      for(const [value,text] of methods){
        const option=document.createElement('option');option.value=value;option.textContent=text;
        option.selected=value===hint.provider;select.append(option);
      }
      methodLabel.append(select);fields.append(methodLabel);
      const accountLabel=document.createElement('label'), identifier=document.createElement('span');
      accountLabel.append(identifier);
      const input=document.createElement('input');input.value=hint.account_hint;input.maxLength=160;
      input.autocomplete='off';input.spellcheck=false;
      accountLabel.append(input);fields.append(accountLabel);row.append(fields);
      const passwordPanel=document.createElement('div');passwordPanel.dataset.directPassword='';
      const passwordLabel=document.createElement('label');passwordLabel.htmlFor='littly-password-'+account;
      passwordLabel.textContent='리틀리 비밀번호';
      const password=document.createElement('input');password.type='password';password.maxLength=1280;
      password.id=passwordLabel.htmlFor;
      password.autocomplete='new-password';password.value=passwordDrafts.get(account)||'';
      const reveal=document.createElement('button');reveal.type='button';reveal.className='btn ghost';
      function showPassword(visible){
        password.type=visible?'text':'password';reveal.textContent=visible?'숨기기':'보기';
        reveal.setAttribute('aria-label',visible?'리틀리 비밀번호 숨기기':'리틀리 비밀번호 보기');
        reveal.setAttribute('aria-pressed',String(visible));
      }
      showPassword(false);
      reveal.addEventListener('click',()=>showPassword(password.type==='password'));
      const passwordField=document.createElement('div');passwordField.className='setup-password-field';passwordField.append(password,reveal);
      passwordPanel.append(passwordLabel,passwordField);
      const passwordActions=document.createElement('div');passwordActions.className='setup-password-actions';
      const passwordStatus=document.createElement('span');
      const editPassword=document.createElement('button');editPassword.type='button';editPassword.className='btn ghost';
      editPassword.textContent='비밀번호 변경';
      passwordActions.append(passwordStatus,editPassword);
      const passwordError=document.createElement('p');passwordError.className='setup-account-status is-error';
      passwordError.setAttribute('role','status');
      passwordError.id='littly-password-error-'+account;password.setAttribute('aria-describedby',passwordError.id);
      const help=document.createElement('small');
      row.append(passwordActions,passwordPanel,passwordError,help);loginRows.append(row);
      function updateMethod(){
        const direct=select.value==='email', kakao=select.value==='kakao';
        identifier.textContent=direct?'리틀리 이메일':kakao?'Chrome에 저장된 카카오 계정':'Chrome에 저장된 로그인 계정';
        input.placeholder=direct?'리틀리에 가입한 이메일':'저장된 로그인 ID 또는 이메일';
        input.setAttribute('aria-label','@'+account+' '+identifier.textContent);
        const email=input.value.trim().toLowerCase(), entry=passwordStatuses.get(account);
        const stored=entry?.email===email&&entry.stored===true;
        const unknown=entry?.email===email&&entry.stored===null;
        passwordActions.hidden=!direct||!canSave||!email;
        passwordStatus.textContent=stored?'비밀번호 저장됨':unknown?'비밀번호 저장 상태를 확인할 수 없어요.':'비밀번호 미저장';
        editPassword.hidden=!stored||passwordEdits.has(account)||Boolean(password.value);
        passwordPanel.hidden=!direct||!canSave||(stored&&!passwordEdits.has(account)&&!password.value);
        password.disabled=reveal.disabled=saving||passwordPanel.hidden;
        if(passwordPanel.hidden)showPassword(false);
        if(!direct){password.value='';passwordDrafts.delete(account);passwordEdits.delete(account);passwordErrors.delete(account);}
        passwordError.textContent=direct&&passwordErrors.has(account)?'비밀번호를 저장하지 못했어요. '+passwordErrors.get(account):'';
        help.textContent=direct?'비밀번호는 이 PC의 Windows 자격 증명 관리자에 저장해요. 실제 로그인은 업로드 전에 확인해요.':
          kakao?'기존 Chrome에서 카카오 로그인을 사용해요.':'연결된 인스타 계정은 업로드 전에 확인해요.';
      }
      select.addEventListener('change',()=>{updateMethod();controls();});updateMethod();
      input.addEventListener('input',()=>{passwordErrors.delete(account);updateMethod();});
      editPassword.addEventListener('click',()=>{passwordEdits.add(account);updateMethod();controls();password.focus();});
    }
    controls();
  }
  function addAccount(){
    if(!canSave||saving)return;
    const account=canonical(accountInput.value);
    if(!/^[a-z0-9_.]{1,30}$/.test(account)){
      accountNotice('인스타 아이디를 한 개 입력해 주세요. 영문·숫자·밑줄·마침표로 30자까지 사용할 수 있어요.',true);return;
    }
    if(accounts.includes(account)){accountNotice('이미 등록한 계정이에요: @'+account,true);return;}
    if(accounts.length>=10){accountNotice('게시 계정은 최대 10개까지 등록할 수 있어요.',true);return;}
    accounts.push(account);accountInput.value='';renderAccounts();changed();
    accountNotice('@'+account+'을 추가했어요. 연결 정보 저장 후 반영돼요.');accountInput.focus();
  }
  add.addEventListener('click',addAccount);
  accountInput.addEventListener('keydown',event=>{
    if(event.key==='Enter'){event.preventDefault();addAccount();}
  });
  form.addEventListener('input',event=>{if(canSave&&!saving&&!event.target.matches('[data-check],[name="onboarding_mode"]'))changed();});
  form.addEventListener('change',event=>{if(canSave&&!saving&&!event.target.matches('[data-check],[name="onboarding_mode"]'))changed();});
  function draftValues(){
    rememberLogins();
    return {publication_accounts:[...accounts],pending_account:accountInput.value,
      discovery_account:form.elements.namedItem('discovery_account').value,
      storefront_url:form.elements.namedItem('storefront_url').value,
      collection:form.elements.namedItem('collection').value,
      littly_logins:Object.fromEntries(accounts.map(account=>[account,{provider:loginHints[account]?.provider||'',account_hint:loginHints[account]?.account_hint||''}]))};
  }
  function restoreValues(values){
    loginRows.replaceChildren();passwordDrafts.clear();passwordEdits.clear();passwordErrors.clear();
    for(const key of Object.keys(loginHints))delete loginHints[key];
    accounts=[...values.publication_accounts];accountInput.value=values.pending_account||'';
    for(const name of ['discovery_account','storefront_url','collection'])form.elements.namedItem(name).value=values[name];
    for(const account of accounts){
      const route=values.littly_logins?.[account];
      if(route)loginHints[account]={provider:route.provider,account_hint:route.account_hint};
    }
    renderAccounts();
  }
  function renderCookieWork(schedule){
    const panel=document.getElementById('cookie-work'),list=document.getElementById('cookie-work-accounts');
    if(!panel||!list||!schedule?.accounts?.length)return;
    const format=new Intl.DateTimeFormat('ko-KR',{timeZone:'Asia/Seoul',hour:'2-digit',minute:'2-digit',hour12:false});
    list.replaceChildren();
    for(const account of schedule.accounts){
      const rounds=schedule.rounds.filter(round=>round.account===account);
      const complete=rounds.filter(round=>round.status==='complete').length;
      const item=document.createElement('li');
      const times=rounds.map(round=>format.format(new Date(round.due*1000)));
      const label=schedule.holds[account]?'확인 필요 · '+schedule.holds[account]:
        times.length?complete+'/5회 완료 · '+times.join(', '):'오늘 예약 생성 대기';
      item.textContent='@'+account+' · '+label;
      list.append(item);
    }
    panel.hidden=false;
  }
  async function request(options,path='/api/installation'){
    const response=await fetch(path,{cache:'no-store',...options});
    const result=await response.json();if(!response.ok)throw new Error(result.error||'연결 설정을 불러오지 못했어요.');return result;
  }
  controls();
  try {
    const result=await request();revision=result.revision;canSave=result.can_save===true;
    accounts=[...new Set(result.values.publication_accounts.map(canonical))];
    for(const name of ['discovery_account','storefront_url','collection'])form.elements.namedItem(name).value=result.values[name];
    savedLogins=result.values.littly_logins||{};
    savedValues=result.values;
    for(const [account,route] of Object.entries(savedLogins)){
      if(route.provider==='email'&&route.account_hint){
        passwordStatuses.set(account,{email:route.account_hint.toLowerCase(),stored:result.littly_password_status?.[account]??null});
      }
    }
    Object.assign(loginHints,savedLogins);renderAccounts();
    renderCookieWork(result.cookie_work);
    notice(!canSave?'이 화면은 미리보기예요. 설정 저장은 설치한 PC의 로컬 화면에서 진행해 주세요.':
      result.configured?'등록한 계정과 연결 정보를 불러왔어요. 변경 후 아래에서 저장해 주세요.':'게시할 인스타 계정을 등록하고 스토어 정보를 저장해 주세요.');
    if(window.HotpostOnboarding)onboarding=window.HotpostOnboarding({
      scope:result.draft_scope,revision,configured:result.configured,canSave,
      read:draftValues,restore:restoreValues,reset:()=>restoreValues(savedValues),
      hasPassword:()=>{rememberLogins();return passwordDrafts.size>0;}
    });
  } catch(error){canSave=false;controls();notice(error.message,true);}
  form.addEventListener('submit',async event=>{
    event.preventDefault();if(!canSave||saving)return;
    if(accountInput.value.trim()){
      onboarding?.show('accounts',true);
      accountNotice('입력한 인스타 계정의 등록 버튼을 먼저 눌러 주세요.',true);accountInput.focus();return;
    }
    if(!accounts.length){
      onboarding?.show('accounts',true);
      accountNotice('게시용 인스타 계정을 한 개 이상 등록해 주세요.',true);accountInput.focus();return;
    }
    rememberLogins();
    const read=name=>form.elements.namedItem(name).value.trim();
    const routes=Object.fromEntries(accounts.filter(account=>loginHints[account]&&
      (loginHints[account].account_hint||loginHints[account].provider==='kakao')).map(account=>[account,loginHints[account]]));
    if(!read('storefront_url')||!read('collection')){
      onboarding?.show('connections',true);notice('내 쿠팡 스토어 주소와 컬렉션 이름을 입력해 주세요.',true);return;
    }
    for(const account of passwordDrafts.keys()){
      if(!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(routes[account]?.account_hint||'')){
        onboarding?.show('connections',true);
        notice('@'+account+'의 리틀리 이메일 주소를 확인해 주세요.',true);return;
      }
    }
    for(const [account,route] of Object.entries(routes)){
      if(route.provider==='email'&&route.account_hint&&savedLogins[account]?.account_hint!==route.account_hint
          && !passwordDrafts.has(account)){
        onboarding?.show('connections',true);
        notice('@'+account+'의 리틀리 이메일과 함께 비밀번호를 입력해 주세요.',true);return;
      }
    }
    const values={publication_accounts:[...accounts],discovery_account:read('discovery_account'),
      storefront_url:read('storefront_url'),collection:read('collection'),littly_logins:routes};
    saving=true;controls();done.hidden=true;notice('연결 정보를 저장하고 있어요…');
    try {
      const result=await request({method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({revision,values})});
      revision=result.revision;savedValues=result.values||values;savedLogins=savedValues.littly_logins||routes;accountNotice('');
      // Reflect server normalization before recording the draft's new baseline.
      for(const name of ['discovery_account','storefront_url','collection'])form.elements.namedItem(name).value=savedValues[name];
      const failures=[], updatePasswordCards=passwordDrafts.size>0;
      passwordErrors.clear();
      for(const [account,password] of passwordDrafts){
        try{
          await request({method:'PUT',headers:{'Content-Type':'application/json'},
            body:JSON.stringify({revision,account,password})},'/api/installation/littly-credential');
          passwordDrafts.delete(account);
          passwordInput(loginRows.querySelector(`[data-account="${account}"]`)).value='';
          passwordEdits.delete(account);
          passwordStatuses.set(account,{email:savedLogins[account].account_hint.toLowerCase(),stored:true});
        }catch(error){failures.push('@'+account);passwordErrors.set(account,error.message);}
      }
      if(updatePasswordCards)renderAccounts();
      onboarding?.saved(revision);
      if(failures.length)notice('연결 정보는 저장했어요. '+failures.join(', ')+' 카드의 비밀번호를 다시 저장해 주세요.',true);
      else{done.hidden=false;notice('저장 완료! 실제 리틀리 로그인과 인스타 연결은 업로드 전에 확인해요.');}
    } catch(error){notice(error.message,true);}finally{saving=false;controls();}
  });
})();
