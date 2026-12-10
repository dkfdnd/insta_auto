(function () {
  'use strict';
  // A browser-local draft, never authentication evidence or operational settings.
  window.HotpostOnboarding=function(options){
    const doc=document, byId=id=>doc.getElementById(id);
    const panels=[...doc.querySelectorAll('[data-step]')];
    const checks=[...doc.querySelectorAll('[data-check]')];
    const modes=[...doc.querySelectorAll('[name="onboarding_mode"]')];
    const message=byId('onboarding-save-status'),resume=byId('onboarding-resume');
    const finishStatus=byId('onboarding-finish-status');
    const key=options.scope?'hotpost.onboarding.v1.'+options.scope:null;
    let mode='full',step='start',completed=false,locked=false,storageBlocked=false,stale=false,unpersisted=false;
    let revision=options.revision,applied=options.configured,baseline=JSON.stringify(options.read());
    let lastValues=options.read();
    const active=()=>panels.filter(p=>mode==='full'||!p.hasAttribute('data-full-only'));
    const dirty=()=>JSON.stringify(options.read())!==baseline||options.hasPassword();
    function validDraft(d){
      const v=d?.values;
      return d?.version===1&&Number.isInteger(d.revision)&&['full','upload'].includes(d.mode)
        &&panels.some(p=>p.dataset.step===d.step)&&typeof d.completed==='boolean'
        &&v&&Array.isArray(v.publication_accounts)&&v.publication_accounts.length<=10
        &&v.publication_accounts.every(a=>typeof a==='string'&&/^[a-z0-9_.]{1,30}$/.test(a))
        &&['discovery_account','storefront_url','collection','pending_account'].every(k=>typeof v[k]==='string')
        &&v.littly_logins&&typeof v.littly_logins==='object'&&!Array.isArray(v.littly_logins)
        &&Object.entries(v.littly_logins).every(([a,r])=>v.publication_accounts.includes(a)&&r
          &&['','email','kakao','google','chrome'].includes(r.provider)&&typeof r.account_hint==='string')
        &&Array.isArray(d.checks)&&d.checks.every(k=>checks.some(c=>c.dataset.check===k));
    }
    function summary(){
      const target=byId('onboarding-summary');target.replaceChildren();
      const saved=doc.createElement('p');saved.textContent=applied&&!dirty()?'계정·스토어 정보: 저장됨':'계정·스토어 정보: 저장 필요';target.append(saved);
      const pending=checks.filter(c=>!c.checked&&active().includes(c.closest('[data-step]')));
      const next=doc.createElement('p');next.textContent=pending.length?'아직 직접 확인하지 않은 항목: '+pending.map(c=>c.closest('[data-step]').dataset.title).join(' · '):'선택한 경로의 준비 항목을 직접 확인했다고 기록했어요.';target.append(next);
      if(!applied||dirty()){
        const button=doc.createElement('button');button.type='button';button.className='btn ghost';button.textContent='연결 정보 저장하러 가기';button.onclick=()=>show('connections',true);target.append(button);
      }
    }
    function persist(){
      if(!options.canSave)return;
      if(stale){unpersisted=true;return;}
      if(!key){storageBlocked=true;message.classList.add('is-error');message.textContent='현재 서버에는 이어하기 지원이 아직 적용되지 않았어요. 업데이트한 게시용 서버로 다시 열어 주세요. 지금 입력은 임시 저장되지 않아요.';return;}
      try{
        window.localStorage.setItem(key,JSON.stringify({version:1,revision,mode,step,completed,
          checks:checks.filter(c=>c.checked).map(c=>c.dataset.check),values:options.read()}));
        storageBlocked=false;unpersisted=false;message.classList.remove('is-error');
        message.textContent='이 브라우저에 진행과 입력을 임시 저장했어요. 비밀번호는 제외돼요.';
      }catch(error){storageBlocked=true;message.classList.add('is-error');message.textContent='브라우저 임시 저장을 사용할 수 없어요. 떠나기 전에 연결 정보를 저장해 주세요. 진행 위치는 복원되지 않을 수 있어요.';}
    }
    function show(id,focus=false){
      const list=active();step=list.some(p=>p.dataset.step===id)?id:'start';
      panels.forEach(p=>p.hidden=p.dataset.step!==step);
      const index=list.findIndex(p=>p.dataset.step===step);
      byId('step-position').textContent=(index+1)+' / '+list.length+' 단계';
      byId('step-progress').max=list.length;byId('step-progress').value=index+1;
      byId('onboarding-steps').replaceChildren();
      list.forEach((panel,i)=>{
        const button=doc.createElement('button');button.type='button';button.className='step-link';
        button.dataset.target=panel.dataset.step;button.textContent=String(i+1).padStart(2,'0')+'  '+panel.dataset.title;
        if(panel.dataset.step===step)button.setAttribute('aria-current','step');
        button.disabled=locked;button.onclick=()=>show(panel.dataset.step,true);byId('onboarding-steps').append(button);
      });
      byId('onboarding-prev').disabled=locked||index===0;
      byId('onboarding-next').disabled=locked;byId('onboarding-next').hidden=index===list.length-1;
      modes.forEach(input=>input.checked=input.value===mode);
      doc.querySelectorAll('[data-practice="full"]').forEach(p=>p.hidden=mode!=='full');
      summary();persist();
      if(focus)panels.find(p=>p.dataset.step===step)?.querySelector('h2')?.focus();
    }
    function clearCompletion(){
      completed=false;finishStatus.textContent='';
    }
    function discard(){
      // Only this installation's temporary draft; saved settings are untouched.
      try{window.localStorage.removeItem(key);}catch(error){}
      options.reset();revision=options.revision;baseline=JSON.stringify(options.read());applied=options.configured;
      lastValues=options.read();
      stale=false;clearCompletion();checks.forEach(c=>c.checked=false);mode='full';resume.hidden=true;show('start',true);
    }
    if(options.canSave&&key){
      try{
        const raw=window.localStorage.getItem(key);
        if(raw){
          const draft=JSON.parse(raw);
          if(!validDraft(draft))throw new Error('invalid draft');
          if(draft.revision!==revision){
            stale=true;resume.hidden=false;byId('resume-message').textContent='다른 화면에서 연결 설정이 바뀌어 최신 설정을 불러왔어요. 이전 임시 입력은 적용하지 않았어요. 임시 입력을 지우면 새 진행을 저장할 수 있어요.';
          }else{
            options.restore(draft.values);mode=draft.mode;step=draft.step;completed=draft.completed;
            checks.forEach(c=>c.checked=draft.checks.includes(c.dataset.check));resume.hidden=false;
            byId('resume-message').textContent='이전에 보던 단계와 입력을 복원했어요. 저장하지 않은 비밀번호는 다시 입력해 주세요.';
          }
        }
      }catch(error){
        storageBlocked=true;stale=true;resume.hidden=false;byId('resume-message').textContent='이전 임시 입력을 읽지 못해 저장된 연결 설정을 불러왔어요. 임시 입력을 지우고 안내를 다시 시작할 수 있어요.';
      }
    }
    byId('resume-discard').disabled=!options.canSave;
    byId('resume-discard').onclick=discard;
    modes.forEach(input=>input.addEventListener('change',()=>{mode=input.value;clearCompletion();show(step);}));
    checks.forEach(input=>input.addEventListener('change',()=>{clearCompletion();summary();persist();}));
    byId('onboarding-prev').onclick=()=>{const list=active();show(list[list.findIndex(p=>p.dataset.step===step)-1].dataset.step,true);};
    byId('onboarding-next').onclick=()=>{const list=active();show(list[list.findIndex(p=>p.dataset.step===step)+1].dataset.step,true);};
    byId('onboarding-finish').onclick=()=>{
      if(!options.canSave)return;
      if(!applied||dirty()){finishStatus.textContent='먼저 수익화 연결 단계에서 계정·스토어 정보를 저장해 주세요.';summary();return;}
      completed=true;persist();finishStatus.textContent='안내를 마쳤어요. 미확인 항목은 필요할 때 이어서 준비하세요. 자동화는 아직 시작하지 않았어요.';
    };
    window.addEventListener('beforeunload',event=>{
      if(options.canSave&&(options.hasPassword()||unpersisted||(storageBlocked&&dirty()))){event.preventDefault();event.returnValue='';}
    });
    window.addEventListener('storage',event=>{
      if(event.key===key){stale=true;message.textContent='다른 탭에서 진행이 변경됐어요. 입력을 보존하려면 현재 탭 내용을 확인한 뒤 새로고침하세요.';message.classList.add('is-error');}
    });
    byId('onboarding-progress').hidden=false;byId('onboarding-navigation').hidden=false;
    lastValues=options.read();
    show(step);
    if(completed)finishStatus.textContent='전에 안내를 마쳤어요. 남은 준비 항목은 위에서 확인할 수 있어요.';
    if(!options.canSave)message.textContent='공유 미리보기에서는 안내만 볼 수 있어요. 입력·이어하기는 설치한 PC에서 사용할 수 있어요.';
    return {
      show,
      changed(){
        const now=options.read();
        const identity=JSON.stringify(now.publication_accounts)!==JSON.stringify(lastValues.publication_accounts)||now.discovery_account!==lastValues.discovery_account;
        const links=now.storefront_url!==lastValues.storefront_url||now.collection!==lastValues.collection||JSON.stringify(now.littly_logins)!==JSON.stringify(lastValues.littly_logins);
        checks.forEach(c=>{if((identity&&['browser','connections','phone'].includes(c.dataset.check))||(links&&c.dataset.check==='connections'))c.checked=false;});
        lastValues=now;clearCompletion();summary();persist();
      },
      saved(nextRevision){revision=nextRevision;options.revision=nextRevision;options.configured=true;applied=true;baseline=JSON.stringify(options.read());stale=false;resume.hidden=true;summary();persist();},
      lock(value){locked=value;show(step);byId('resume-discard').disabled=value||!options.canSave;}
    };
  };
})();
