const test=require('node:test'), assert=require('node:assert/strict'), fs=require('node:fs'), vm=require('node:vm'), path=require('node:path');
const {parseHTML}=require(process.env.HOTPOST_TEST_DOM || '../remotion/node_modules/linkedom');
const html=fs.readFileSync(path.join(__dirname,'../web/completed.html'),'utf8');
const code=fs.readFileSync(path.join(__dirname,'../web/completed.js'),'utf8');
const reviewScripts=['workflow-rules.js','video-review.js'].map(file=>fs.readFileSync(path.join(__dirname,'../web',file),'utf8'));
const tick=()=>new Promise(resolve=>setImmediate(resolve));
const fixtures=[
 {shortcode:'old',username:'history',title:'지난달 완성한 영상',completed_at:'2026-09-01T10:00:00+09:00',media:{cover:'/old.png',final:'/old.mp4'}},
 {shortcode:'new',username:'creator',title:'표지 첫 줄\n표지 둘째 줄',completed_at:'2026-10-31T00:30:00+09:00',media:{cover:'/new.png',final:'/new.mp4'}},
 {shortcode:'missing',username:'archive',title:'',completed_at:null,media:{cover:null,final:null}}
];
function harness(fetch, saved=new Map()){
 const {document,window}=parseHTML(html); const mounts=[],closed=[];
 window.PostPreparation={mount:(root,post)=>{mounts.push(post.shortcode);root.innerHTML='<p>기존 게시물 준비 화면</p>';return {close:()=>closed.push(post.shortcode)};}};
 const localStorage={getItem:key=>saved.get(key) ?? null,setItem:(key,value)=>saved.set(key,value),removeItem:key=>saved.delete(key)};
 const context=vm.createContext({window,document,fetch,console,Date,URLSearchParams,AbortController,localStorage,matchMedia:()=>({matches:false})});
 for(const script of [...reviewScripts,code]) vm.runInContext(script,context);
 return {window,document,mounts,closed};
}
test('archive shows all dates, orders completions, searches and keeps unavailable completions visible',async()=>{
 const h=harness(async()=>({ok:true,json:async()=>({posts:fixtures})}));await tick();
 const cards=()=>Array.from(h.document.querySelectorAll('.archive-card'),el=>el.dataset.code);
 assert.deepEqual(cards(),['new','old','missing']);
 assert.equal(h.document.querySelector('#archive-count').textContent,'3');
 assert.match(h.document.querySelector('[data-code=missing]').textContent,/파일을 확인할 수 없어요/);
 assert.equal(h.document.querySelectorAll('.archive-month').length,3);
 const search=h.document.querySelector('#archive-query');search.value='HISTORY';search.dispatchEvent(new h.window.Event('input'));
 assert.deepEqual(cards(),['old']);
 search.value='없음';search.dispatchEvent(new h.window.Event('input'));
 assert.equal(h.document.querySelector('#archive-empty').hidden,false);
 search.value='';search.dispatchEvent(new h.window.Event('input'));
 const sort=h.document.querySelector('#archive-sort');sort.querySelector('[value=oldest]').selected=true;sort.dispatchEvent(new h.window.Event('change'));
 assert.deepEqual(cards(),['old','new','missing']);
});

test('stored workflow checks follow the exact edition across review openings and page reloads',async()=>{
 const saved=new Map();
 const load=async url=>({ok:true,json:async()=>url.startsWith('/api/completed-posts') ? {posts:fixtures} : {
   review_id:url.includes('.B')?'new.B':url.includes('old')?'old':'new.A',editions:[],media:{},script:'원고 <별도 태그>'
 }});
 const h=harness(load,saved);await tick();
 const open=async code=>{h.document.querySelector('[data-review="'+code+'"]').click();await tick();};
 const checkbox=()=>h.document.querySelector('[data-rule-check]');
 const close=()=>h.document.querySelector('button[data-close]').click();
 await open('new');
 assert.match(h.document.querySelector('.video-review-script').textContent,/원고 <별도 태그>/);
 checkbox().checked=true;
 checkbox().dispatchEvent(new h.window.Event('change',{bubbles:true}));
 assert.match(h.document.querySelector('[data-review-count]').textContent,/^1 /);
 close();await open('old');
 assert.equal(checkbox().hasAttribute('checked'),false);
 close();await open('new');
 assert.equal(checkbox().hasAttribute('checked'),true);
 const reloaded=harness(load,saved);await tick();
 reloaded.document.querySelector('[data-review="new"]').click();await tick();
 assert.equal(reloaded.document.querySelector('[data-rule-check]').hasAttribute('checked'),true);
});
test('archive opens the existing preparation view and closes it on Escape',async()=>{
 const methods=[];const h=harness(async(url,options)=>{methods.push(options.method||'GET');return {ok:true,json:async()=>({posts:fixtures})};});await tick();
 h.document.querySelector('[data-open=new]').click();
 assert.deepEqual(h.mounts,['new']);assert.equal(h.document.querySelector('#archive-modal').hidden,false);
 h.document.dispatchEvent(new h.window.Event('keydown')); // An unrelated key keeps the dialog open.
 assert.equal(h.document.querySelector('#archive-modal').hidden,false);
 const escape=new h.window.Event('keydown');escape.key='Escape';h.document.dispatchEvent(escape);
 assert.deepEqual(h.closed,['new']);assert.equal(h.document.querySelector('#archive-modal').hidden,true);
 assert.deepEqual(methods,['GET']);
});
test('load failure offers a retry and never presents an empty archive as a successful result',async()=>{
 let calls=0;const h=harness(async()=>{if(++calls===1)return {ok:false};return {ok:true,json:async()=>({posts:[]})};});await tick();
 assert.equal(h.document.querySelector('#archive-retry').hidden,false);
 assert.match(h.document.querySelector('#archive-result').textContent,/불러오지 못했어요/);
 h.document.querySelector('#archive-retry').click();await tick();
 assert.equal(calls,2);assert.equal(h.document.querySelector('#archive-retry').hidden,true);
 assert.match(h.document.querySelector('#archive-empty').textContent,/아직 완성/);
});

test('account tabs compare the matching original and upload and open the posted edition', async()=>{
 const result={posts:fixtures,performance:{originals:{new:{username:'creator',views:2500}},accounts:[
   {username:'publisher',uploads:[{shortcode:'published',production_shortcode:'new.B',reference_shortcode:'new',
     can_open:true,metrics:{title:'실제로 게시한 영상',views:980,likes:9,comments:0}}]},
   {username:'other',uploads:[{shortcode:'unlinked',metrics:{views:81}}]},
 ]}};
 const h=harness(async()=>({ok:true,json:async()=>result})); await tick();
 h.document.querySelector('[data-account=publisher]').click();
 const matched=h.document.querySelector('[data-code=published]');
 assert.match(matched.querySelector('.archive-metrics-column').textContent,/2,500/);
 assert.match(matched.querySelectorAll('.archive-metrics-column')[1].textContent,/980/);
 matched.querySelector('[data-open]').click();
 assert.deepEqual(h.mounts,['new.B']);
 h.document.querySelector('[data-account=other]').click();
 assert.match(h.document.querySelector('[data-code=unlinked]').textContent,/원본 연결 미확인/);
 assert.equal(h.document.querySelector('[data-code=unlinked] [data-open]'),null);
});
