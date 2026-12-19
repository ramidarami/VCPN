"""The local setup panel. Inserted into the offline console before CSP hashing."""

STYLE = """
.tabs{max-width:100%;flex-wrap:wrap}
#devices{display:grid;grid-template-columns:minmax(0,1.85fr) minmax(282px,1fr);gap:20px;align-items:start}
#devices .card{margin-bottom:14px;padding:18px 20px}
#devices h2{font-size:16px}
#devices .device-group h2{display:flex;align-items:center;gap:10px}
#devices .device-group h2:before{content:'';display:inline-block;width:3px;height:16px;border-radius:3px;background:var(--holo);box-shadow:0 0 12px #22d3ee66}
#devices .device-group>p{margin:6px 0 12px}
.device-row{padding:11px 0;border-top:1px solid #38bdf829}
.device-row:last-child{padding-bottom:0}
.device-pick{display:grid;gap:12px;grid-template-columns:18px 1fr auto;align-items:center;cursor:pointer;min-height:30px}
.device-pick b{font-size:14px;line-height:1.3}
.device-pick:has(:checked) b{color:var(--holo)}
.device-pick:has(:disabled){cursor:default}
.device-pick:has(:disabled) b{color:var(--sub)}
.device-pick .tag{padding:2px 9px;box-shadow:none;font-size:11.5px}
.device-idle{background:#94a3b812;border-color:#94a3b836;color:#afc5dc}
.device-ready{background:#0ea5e911;border-color:#38bdf844;color:#9bdeff}
.device-row p,.device-row .row{margin-left:30px}
.device-row p{font-weight:400}
.device-row .device-password{display:block;margin:8px 0 0 30px;font-size:12px}
.device-row .device-password input{margin:6px 0}
.device-row .row{gap:8px;margin-top:6px}
.device-row button{padding:5px 10px;font-size:12px}
.device-row code{user-select:all;font-size:12.5px}
#devices .summary{position:sticky;top:18px;background:var(--glass-hi)}
.device-review h2{margin-bottom:5px}
.device-review .picks{list-style:none;padding:0;margin:14px 0;max-height:30vh;overflow:auto}
.device-review li{display:flex;align-items:baseline;justify-content:space-between;gap:8px;padding:7px 0;border-top:1px solid #38bdf826}
.device-review li:last-child{border-bottom:1px solid #38bdf826}
.device-review li small{text-align:right}
#primaryEngine{width:100%;margin:6px 0 10px}
.device-review .actions{display:flex;gap:8px;align-items:center;margin-top:14px}
.device-review .primary{flex:1}
.device-review .remove{background:#572936;color:#ffe4e6;border-color:#fb718577}
#deviceScanStatus{margin:0 0 12px}
#deviceIssue{margin-bottom:14px}
#deviceMode{display:flex;gap:4px;margin-top:14px}
#deviceMode button{flex:1;color:var(--sub);padding:6px}
#deviceMode button[aria-pressed=true]{color:var(--holo);background:#22d3ee19;border-color:var(--line-hi)}
#deviceReview{width:min(480px,94vw);max-height:90vh;background:#071427;color:var(--ink);border:1px solid var(--line-hi);border-radius:18px;padding:22px;box-shadow:0 18px 64px #0009}
#deviceReview::backdrop{background:#000914bb;backdrop-filter:blur(5px)}
#deviceReview p{color:#bcd1e8;margin-top:10px;font-size:13.5px;white-space:pre-line}
#deviceReview h2{color:var(--holo)}
main:has(#devices:not([hidden])) .intro{margin:15px 0 12px}
main:has(#devices:not([hidden])) #path{max-width:min(59vw,670px);text-overflow:ellipsis;white-space:nowrap;overflow:hidden;direction:rtl;text-align:left}
main:has(#devices:not([hidden])) .tabs{margin-bottom:14px}
#devices .device-group{padding:16px 18px 12px}
#devices .device-group>p{margin:3px 0 11px;line-height:1.55}
.device-row{padding:5px 0;line-height:1.45}
.device-pick{min-height:39px;grid-template-columns:19px minmax(0,1fr) auto auto;gap:10px;border-radius:9px;padding:4px 7px}
.device-pick:not(:has(:disabled)):hover{background:#0780aa24}
.device-pick:has(:checked){background:#0dc5cd18;box-shadow:inset 0 0 0 1px #18ddcb70}
.device-pick .tag{grid-column:4;grid-row:1}
.device-pick .origin{grid-column:3;grid-row:1;color:#a2bbcf;font:12px ui-monospace,monospace}
.device-row p{margin:1px 6px 4px 36px;font-size:12px}
.device-row .contact{color:#8cccd9}
#devices .summary{padding:19px}
#deviceAll{width:100%;margin:14px 0 0;color:var(--holo);background:#0734495e}
#deviceNext,#deviceHint{line-height:1.65;font-size:13px;margin:14px 0}
#devices details{margin-top:16px;padding-top:12px;border-top:1px solid #40799855}
#devices summary{color:#a3c2d9;cursor:pointer;font-size:13px}
#devices details p{margin:9px 0}
#deviceReviewOpen:disabled{color:#b1c7d7;background:#203450;border-color:#223850;opacity:1;box-shadow:none}
#devices input[type=checkbox]{border-radius:5px}
@media(max-width:880px){#devices{grid-template-columns:1fr;gap:0}#devices .summary{position:static}#devices .card{padding:15px}
#devices:has(.device-pick input:checked) .summary .actions{position:fixed;bottom:12px;left:14px;right:14px;z-index:5;background:#081a30;border:1px solid #3ca7ae;padding:10px;border-radius:14px}
#devices:has(.device-pick input:checked) .summary{backdrop-filter:none;transform:none;overflow:visible}}
@media(max-width:550px){.device-pick{grid-template-columns:19px minmax(0,1fr) auto;gap:3px 9px}.device-pick .origin{grid-column:2;grid-row:2;font-size:11px}.device-pick .tag{grid-column:3}
.tabs button{padding:7px 8px;font-size:12.5px}.tabs{gap:1px;padding:3px}#devices .device-group{padding:12px}}
"""

HTML = """
<div id="devices" hidden>
  <div>
    <p id="deviceScanStatus" role="status"></p>
    <div id="deviceIssue" role="alert" class="warn" hidden></div>
    <div id="deviceList"></div>
  </div>
  <aside class="card summary device-review">
    <div class="pair"><h2 data-i="연결할 도구|Your selection"></h2><span class="tag" id="deviceCount"></span></div>
    <div id="deviceMode">
      <button id="chooseAdd" aria-pressed="true" data-i="연결|Connect"></button>
      <button id="chooseRemove" aria-pressed="false" data-i="연결 해제|Disconnect"></button>
    </div>
    <button id="deviceAll" data-i="사용 가능한 항목 선택|Select available"></button>
    <ul class="picks" id="devicePicks"></ul>
    <div id="primaryField" hidden>
      <label for="primaryEngine" data-i="선택한 앱에 연결할 엔진|Engine for selected apps"></label>
      <select id="primaryEngine"></select>
    </div>
    <p id="deviceHint" aria-live="polite"></p>
    <div class="actions">
      <button id="deviceClear" disabled data-i="선택 취소|Clear"></button>
      <button id="deviceReviewOpen" class="primary" disabled data-i="선택 검토|Review selection"></button>
    </div>
    <p id="deviceNext" role="status"></p>
    <button id="deviceOverview" data-i="다음 · 첫 검사|Next · Checks"></button>
    <button id="showProjectLinks" data-i="AI에게 질문|Ask AI"></button>
    <details><summary data-i="어떤 설정이 바뀌나요?|What changes?"></summary>
      <p data-i="앱 등록은 사용자 계정에 저장됩니다. 프로젝트별 목표, 기억, 검사 권한은 따로 관리합니다. 기본값은 문맥 주입과 자동 검사 모두 꺼짐입니다.|Agent registration is saved to your profile. Goals, memory and test permissions stay with each project. Injection and automatic testing start off."></p>
      <p data-i="연결 해제에서 설정을 복구할 수 있습니다. 삭제할 때는 vcpn uninstall을 실행하세요.|Disconnect restores managed settings. Use vcpn uninstall to remove VCPN."></p>
    </details>
  </aside>
  <dialog id="deviceReview" aria-labelledby="reviewHeading" class="device-review">
    <h2 id="reviewHeading"></h2>
    <ul id="reviewPicks" class="picks"></ul>
    <p id="reviewText"></p>
    <div class="actions">
      <button id="deviceCancel" autofocus data-i="취소|Cancel"></button>
      <button id="deviceApprove" class="primary"></button>
    </div>
  </dialog>
</div>
"""

SCRIPT = r"""
const connections=(()=>{
  const selected=new Set(), dialog=$('deviceReview'), passwords=new Map();
  let report=null, removing=false, primary='', busy=false, pending=null, dirty=true;
  const items=()=>report?.items??[];
  const chosen=()=>items().filter(d=>selected.has(d.id));
  const isLive=d=>d.kind==='engine' && !!d.endpoint;
  const canChoose=d=>removing ? d.registered && (d.kind==='engine'||d.status!=='conflict') :
    d.status==='available' && !isLive(d) && (!d.registered||d.kind==='engine');
  const group=kind=>({
    engine:T('이 PC의 AI','Local AI'),app:T('채팅 · 개발 앱','Chat and coding apps'),mcp:T('코딩 앱','Coding apps')
  })[kind];
  const intro=kind=>({
    engine:T('연결하면 이 창에서 바로 질문할 수 있어요.','Connect to ask a question right here.'),
    app:T(' 직접 설정이 필요한 앱은 고급 연결을 확인하세요.',
          'For manual setup, expand the connection details.'),
    mcp:T('앱이 이 폴더의 검사 결과를 읽도록 허용합니다. 모델을 연결할 필요는 없어요.','Let an app read check results for this folder. No local model needed.')
  })[kind];
  const reasons=new Map([
    ['Profile found. Executable not confirmed. Only settings can be verified.','프로필만 발견했습니다. 실행 파일을 확인할 수 없어 설정만 검증합니다.'],
    ['A project registration already exists or conflicts here.','이 프로젝트에 이미 등록됐거나 설정이 충돌합니다.'],
    ['Stop the single-engine route before linking engines.','수동으로 연결한 프록시를 먼저 중지하세요.'],
    ['Local API responded. Confirm ownership before use.','응답을 확인했습니다. 직접 관리하는 로컬 엔진만 선택하세요.'],
    ['Unexpected service on the configured port.','지정 포트에서 다른 서비스가 감지됐습니다.'],
    ['Installed or saved. Start the local API and refresh.','앱에서 로컬 서버를 시작한 뒤 다시 찾아보세요.'],
    ['Unknown protected API.','확인되지 않은 인증 서버입니다.'],
    ['Protected engine. Enter its key for this session only.','인증이 필요합니다. 키는 현재 세션에만 사용합니다.'],
    ['Service identity changed. Remove the saved link first.','서비스가 바뀌었습니다. 저장한 연결부터 해제하세요.'],
    ['Connected to this project.','프록시 응답 확인'],
    ['Listener changed. Disconnect and confirm again.','응답하는 프로세스가 바뀌었습니다. 해제 후 다시 승인하세요.'],
    ['Manual setup in client settings: use the selected proxy URL and its local key.','앱에서 프록시 주소와 이 프로젝트의 키를 직접 설정하세요.'],
    ['No verified settings adapter. Use a proxy endpoint only if the host supports it.','직접 등록을 지원하지 않습니다. 앱에서 프록시 주소 설정을 지원하는 경우에만 연결하세요.'],
    ['No client or user profile detected.','프로그램이나 사용자 설정을 찾지 못했습니다.'],
    ['Existing link, changed file or unsupported profile. Check settings.','기존 연결, 파일 변경 또는 설정 형식을 확인하세요.']
  ]);
  function badge(d){
    if(d.project_override)return [T('폴더 설정 우선','Folder override'),'quiet'];
    if(d.status==='conflict')return [T('충돌','Conflict'),'quiet'];
    if(isLive(d))return [d.id===report.active?T('연결됨 · 기본','Connected · default'):T('연결됨','Active'),''];
    if(d.registered)return d.kind==='engine'?[T('재승인 필요','Reconfirm'),'quiet']:[T('등록됨','Registered'),''];
    if(d.profile_only)return [T('설정만 발견','Profile only'),'device-idle'];
    if(d.status==='available')return [T('연결 가능','Available'),'device-ready'];
    if(!d.detected)return [T('미탐지','Not detected'),'device-idle'];
    return [d.kind==='app'?T('직접 설정','Manual setup'):T('꺼짐','Offline'),'device-idle'];
  }
  function showList(target,list){
    target.replaceChildren();
    for(const d of list){
      const line=el(target,'li');
      el(line,'b',d.label);el(line,'small',d.origin||group(d.kind));
    }
  }
  function summary(){
    const list=chosen(),needEngine=!removing&&list.some(d=>d.kind==='app');
    showList($('devicePicks'),list);
    put('deviceCount',list.length+T('개 선택',' selected'));
    const options=$('primaryEngine');
    $('primaryField').hidden=!needEngine;
    options.replaceChildren();
    options.add(new Option(T('엔진을 선택하세요','Choose an engine'),''));
    for(const d of items())if(d.kind==='engine'&&(selected.has(d.id)||isLive(d)))
      options.add(new Option(d.label+' · '+d.origin,d.id));
    options.value=primary;
    primary=options.value;
    const missing=needEngine&&!primary;
    const secure=list.some(d=>!removing&&d.auth_required&&!passwords.get(d.id)?.value);
    $('deviceAll').hidden=removing||!items().some(d=>canChoose(d)&&!d.profile_only&&!d.auth_required&&!selected.has(d.id));
    $('deviceOverview').disabled=busy||!!list.length;
    $('deviceClear').disabled=busy||!list.length;
    $('deviceReviewOpen').disabled=busy||!list.length||missing||secure;
    $('deviceReviewOpen').classList.toggle('remove',removing);
    put('deviceReviewOpen',removing?T('해제 검토','Review removal'):T('연결 검토','Review connections'));
    $('chooseAdd').setAttribute('aria-pressed',String(!removing));
    $('chooseRemove').setAttribute('aria-pressed',String(removing));
    put('deviceHint',secure?T('인증이 필요한 엔진의 키를 입력하세요.','Enter the selected engine key.'):missing?T('사용할 엔진을 지정하세요.','Choose an engine.'):
      removing?T('VCPN이 관리하는 항목만 해제합니다.','Remove only connections managed by VCPN.'):
      list.length?T('승인 전에 변경 내용을 확인할 수 있습니다.','Review the changes before approval.'):T('원하는 항목을 선택하세요. 승인 전에는 설정이 바뀌지 않습니다.','Choose what to connect. Nothing changes before approval.'));
  }
  function forgetKeys(){for(const field of passwords.values())field.value=''}
  function render(){
    const list=$('deviceList');
    forgetKeys();passwords.clear();
    list.replaceChildren();
    const count=items().filter(d=>d.detected).length, conflicts=items().filter(d=>d.status==='conflict').length;
    const running=items().filter(isLive).length, agents=items().filter(d=>d.kind==='mcp'&&d.registered).length;
    put('deviceScanStatus',busy?T('연결 상태 확인 중…','Checking connections…'):!report?'':
      T('탐지 '+count+'개 · 연결된 AI '+running+'개 · 코딩 앱 '+agents+'개 등록 · 충돌 '+conflicts+'개',
        count+' detected · '+running+' active engines · '+agents+' registered coding apps · '+conflicts+' conflicts'));
    const linked=running+agents>0;
    $('deviceNext').hidden=$('deviceOverview').hidden=$('showProjectLinks').hidden=!linked;
    $('showProjectLinks').hidden=!running;
    $('deviceOverview').hidden=false;
    $('deviceOverview').className='primary';
    put('deviceOverview',linked?T('다음 · 첫 검사','Next · Checks'):T('연결 없이 검사로 이동','Continue without connecting'));
    put('deviceNext',[running?T('‘AI에게 질문’에서 바로 사용할 수 있어요.','Open Ask AI to start.'):'',agents?T('등록한 에이전트에서 프로젝트를 다시 여세요.','Reopen the project in your agent.'):''].join(' '));
    for(const kind of ['engine','mcp','app']){
      const members=items().filter(d=>d.kind===kind);
      if(!members.length&&kind!=='engine')continue;
      const section=el(list,'section','','card device-group');
      members.sort((a,b)=>Number(canChoose(b)||b.registered)-Number(canChoose(a)||a.registered));
      el(section,'h2',group(kind));el(section,'p',intro(kind));
      if(!members.length&&!busy)el(section,'p',T('엔진을 실행하고 다시 찾아보세요.','Start your engine and scan again.'));
      let others=null;
      for(const d of members){
        const unavailable=!d.registered&&!canChoose(d)&&d.status!=='conflict';
        if(unavailable&&!others){
          others=el(section,'details');
          el(others,'summary',T('지금 연결할 수 없는 항목','Currently unavailable'));
        }
        const line=el(unavailable?others:section,'div','','device-row'), label=el(line,'label','','device-pick');
        const input=el(label,'input');input.type='checkbox';input.disabled=!canChoose(d);
        input.checked=selected.has(d.id);input.dataset.device=d.id;
        input.onchange=()=>{
          if(input.checked)selected.add(d.id);else selected.delete(d.id);
          const field=passwords.get(d.id);
          if(field){field.parentNode.hidden=!input.checked;if(!input.checked)field.value=''}
          summary();
        };
        el(label,'b',d.label); const [text,style]=badge(d);el(label,'span',text,'tag '+style);
        if(d.origin)label.title=d.origin;
        if(d.reason&&!['Local API responded. Confirm ownership before use.','Connected to this project.','No client or user profile detected.'].includes(d.reason))
          el(line,'p',ko?(d.reason_ko||reasons.get(d.reason)||d.reason):d.reason);
        if(d.project_override)el(line,'p',T('이 폴더는 기존 연결을 사용합니다. 다른 프로젝트의 등록은 유지됩니다.','This folder uses an existing connection. Other registrations are unchanged.'));
        else if(d.kind==='mcp'&&d.registered)el(line,'p',contact(d.seen),'contact').dataset.client=d.id;
        if(!removing&&kind==='engine'&&d.auth_required&&canChoose(d)){
          const name=el(line,'label',T('엔진 키 · 현재 세션에만 사용','Engine key · this session only'),'device-password');
          name.hidden=!input.checked;
          const password=el(name,'input');password.type='password';password.autocomplete='off';
          password.oninput=summary;
          password.spellcheck=false;passwords.set(d.id,password);
        }
        if(isLive(d)){
          const more=el(line,'details');
          el(more,'summary',T('다른 채팅 앱에 직접 연결','Manual connection for another app'));
          const row=el(more,'div','','row');
          el(row,'code',d.endpoint+'/v1');
          el(row,'button',T('주소 복사','Copy URL')).onclick=async()=>{
            try{await navigator.clipboard.writeText(d.endpoint+'/v1');notify(T('OpenAI 호환 주소를 복사했습니다.','Copied OpenAI-compatible URL.'))}
            catch{notify(T('주소를 복사하지 못했습니다.','Copy failed.'))}
          };
          if(d.label.startsWith('Ollama'))el(row,'button',T('Ollama 기본 주소','Ollama base URL')).onclick=async()=>{
            try{await navigator.clipboard.writeText(d.endpoint);notify(T('Ollama 기본 주소를 복사했습니다.','Ollama base URL copied.'))}
            catch{notify(T('주소를 복사하지 못했습니다.','Copy failed.'))}
          };
          el(row,'button',T('키 복사','Copy key')).onclick=async()=>{
            try{
              const result=await request('device_key',{id:d.id});
              await navigator.clipboard.writeText(result.key);
              notify(T('이 프로젝트의 비공개 키를 복사했습니다.','Private project key copied.'));
            }catch{notify(T('키를 복사하지 못했습니다.','Could not copy the key.'))}
          };
          if(report.active!==d.id)el(row,'button',T('기본 엔진 지정','Make primary')).onclick=()=>review('select_engine',[d]);
        }
      }
    }
    summary();
  }
  function review(op,list){
    if(!list.length||busy||locked||closed)return;
    const remove=op==='remove_devices',makePrimary=op==='select_engine',app=!remove&&list.some(d=>d.kind==='app');
    if(app&&!primary)return;
    const engine=items().find(d=>d.id===primary);
    const notes=[];
    if(remove)notes.push(T('선택한 연결을 해제하고 변경한 설정을 복구합니다.','Disconnect the selected items and restore managed settings.'));
    else{
      if(list.some(d=>d.kind==='engine')||app)
        notes.push(T('선택한 로컬 엔진을 직접 관리하며 요청을 외부로 전달하지 않음을 확인합니다.',
                     'I control the selected local engines and confirm they do not forward requests externally.'));
      if(list.some(d=>d.kind==='engine'))
        notes.push(T('자동 모드는 프로젝트 관련 질문에만 목표와 승인된 저장 진단을 공유합니다.',
                     'Automatic mode shares project goals and approved saved diagnostics only on relevant requests.'));
      if(app)notes.push(T('앱에서 사용할 엔진 · ','Engine for apps · ')+engine.label+' · '+engine.origin);
      if(list.some(d=>d.kind!=='engine'))
        notes.push(T('선택한 앱의 사용자 설정을 백업하고 수정합니다.','Back up and update the selected user settings.'));
    }
    notes.push(T('프로젝트 · ','Project · ')+(report.project||data.name));
    put('reviewHeading',remove?T('해제할 연결','Disconnect integrations'):
      makePrimary?T('기본 엔진 변경','Change primary engine'):T('선택한 연결 승인','Approve connections'));
    showList($('reviewPicks'),list);put('reviewText',notes.join('\n\n'));
    put('deviceApprove',remove?T('해제하고 복구','Disconnect and restore'):
      makePrimary?T('변경 승인','Approve change'):T('승인하고 연결','Approve and connect'));
    $('deviceApprove').classList.toggle('remove',remove);
    pending={op,fields:makePrimary?{id:list[0].id,consent:true}:
      {selected:list.map(({id,fingerprint})=>({id,fingerprint})),primary:app?primary:'',consent:true}};
    dialog.showModal();
  }
  async function send(op='devices',fields={}){
    if(closed||busy||locked)return;
    const edit=op!=='devices';
    busy=true;dirty=false;
    if(edit)locked=true;
    $('devices').inert=true;
    $('deviceIssue').hidden=true;
    put('deviceScanStatus',T('연결 상태 확인 중…','Checking connections…'));
    try{
      const next=await request(op,fields);
      if(!Array.isArray(next.items))throw new Error(T('응답을 확인할 수 없습니다.','Unexpected response.'));
      report=next;selected.clear();primary='';
      if(edit){
        await refresh(true);
        notify(op==='remove_devices'?T('연결 해제 완료','Disconnected.'):T('선택한 설정을 적용했습니다.','Selected settings applied.'));
      }
    }catch(e){
      report=null;selected.clear();primary='';
      put('deviceIssue',e.message+' · '+T('연결 대상을 다시 찾아보세요.','Scan again to review the current state.'));
      $('deviceIssue').hidden=false;
      if(edit)await refresh();
    }finally{
      busy=false;if(edit)locked=false;
      $('devices').inert=false;if(!closed){render();journey.linkState(report);if(data)journey.render(data,false)}
    }
  }
  function mode(value){
    if(removing===value)return;
    removing=value;selected.clear();primary='';render();
  }
  $('chooseAdd').onclick=()=>mode(false);
  $('chooseRemove').onclick=()=>mode(true);
  $('deviceOverview').onclick=()=>journey.goto('checksPage');
  $('deviceAll').onclick=()=>{
    for(const d of items())if(canChoose(d)&&!d.auth_required&&!d.profile_only)selected.add(d.id);
    render()
  };
  $('deviceClear').onclick=()=>{selected.clear();primary='';render()};
  $('primaryEngine').onchange=()=>{primary=$('primaryEngine').value;summary()};
  $('deviceReviewOpen').onclick=()=>review(removing?'remove_devices':'apply_devices',chosen());
  $('deviceCancel').onclick=()=>dialog.close();
  dialog.onclose=()=>{pending=null;forgetKeys()};
  $('deviceApprove').onclick=()=>{
    const item=pending;pending=null;
    if(item?.op==='apply_devices'){
      for(const row of item.fields.selected){
        const value=passwords.get(row.id)?.value;
        if(value)row.credential=value;
      }
    }
    forgetKeys();dialog.close();
    if(item){
      send(item.op,item.fields);
      for(const row of item.fields.selected||[])delete row.credential;
    }
  };
  window.addEventListener('pagehide',forgetKeys);
  $('showProjectLinks').onclick=()=>journey.goto('ask');
  function contact(signal){
    if(!signal)return T('도구 호출 대기','Waiting for a tool call');
    return (signal.stage==='requested'?T('마지막 호출','Last call'):T('초기 연결','Initialized'))+' · '+new Date(signal.at*1000).toLocaleString()
  }
  return {
    sessions(profiles){
      for(const n of document.querySelectorAll('#deviceList .contact')){
        const profile=profiles.find(i=>i.id===n.dataset.client);
        if(profile)n.textContent=contact(profile.seen)
      }
    },
    open(){if(dirty&&!dialog.open)send()},
    leave(){forgetKeys();dirty=true;selected.clear();removing=false;},
    translate(){if(report||busy)render()},
    invalidate(){dirty=true},
    offline(){if(dialog.open)dialog.close();forgetKeys();dirty=true;selected.clear();report=null}
  };
})();
"""
