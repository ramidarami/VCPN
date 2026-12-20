"""Local, bilingual approval and recovery controls for the structural reference."""
STYLE = """
#structure{border:1px solid #2d4e69;border-radius:16px;margin:0 0 18px;background:linear-gradient(115deg,#122537,#101b2b);padding:18px 21px}
#structure[data-tone=violation]{border-color:#975060;background:linear-gradient(110deg,#311e2a,#211e2a)}
#structure[data-tone=review]{border-color:#8b6b3e}
#structure .sg-head{display:flex;gap:14px;align-items:center;flex-wrap:wrap}
#structure .sg-icon{background:#123d4d;color:#79dfff;border-radius:12px;width:42px;height:42px;display:grid;place-items:center;flex:none}
#structure[data-tone=violation] .sg-icon{background:#532b3b;color:#ffabb6}
#structure .sg-title{flex:1;min-width:min(240px,100%)}
#structure h2{font-size:17px}
#structure #sgDescription{margin-top:3px;color:#bccde0}
#structure #sgInfo{color:#98afc5;font-size:12px}
#structure #sgFindings{max-height:32vh;overflow:auto;margin:10px 0 5px}
#structure .sg-path{padding:11px 0;border-top:1px solid #ffffff20}
#structure .sg-path code{font-size:13px;font-weight:600;color:#ffe1e5;overflow-wrap:anywhere;unicode-bidi:isolate}
#structure .sg-fact{color:#fbd7be;font-size:13px;margin-top:3px;unicode-bidi:plaintext}
#structure .sg-foot{margin-top:12px;align-items:baseline}
#structure #sgRules{border-top:1px solid #ffffff20;margin-top:14px;padding-top:12px}
#structure #sgRules[open] summary{margin-bottom:16px}
#sgRules textarea{min-height:52px;font:13px/1.5 Consolas,monospace}
#sgRules .sg-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(235px,100%),1fr));gap:14px;margin:15px 0 0}
#sgRules small{display:block;margin-top:4px}
#sgRules .row{margin-top:10px}
#structure .sg-restore{background:#ffd3d7;color:#421a23;border-color:transparent}
@media(max-width:560px){#structure{padding:16px}#structure .sg-icon{display:none}#structure .sg-head>button{width:100%}}
"""
HTML = """
<section id="structure" hidden aria-labelledby="sgTitle">
<div class="sg-head">
<span class="sg-icon"><svg width="25" height="25" viewBox="0 0 24 24" stroke="currentColor" stroke-width="1.6" fill="none" aria-hidden="true"><path d="M12 2 4 5v6q0 7 8 11 8-4 8-11V5Z"/><path d="m10 9-3 3 3 3m4-6 3 3-3 3"/></svg></span>
<div class="sg-title" aria-live="polite"><h2 id="sgTitle"></h2><p id="sgDescription"></p></div>
<button id="sgAccept" class="primary" data-i="현재 구조 보호하기|Protect this version"></button>
<button id="sgSettings" data-i="보호 규칙|Review rules"></button>
</div>
<div id="sgFindings" hidden></div>
<div class="pair sg-foot"><span id="sgInfo"></span><small data-i="코드 실행 없음 · 기능 검증은 별도|No code execution · Behavior unverified by this check"></small></div>
<details id="sgRules">
<summary data-i="변경 범위 및 계약 설정|Edit scope and contracts"></summary>
<label class="row"><input type="checkbox" id="sgLock" checked><span data-i="현재 함수와 클래스의 삭제·선언 변경·빈 구현 전환을 위반으로 표시|Flag deletion, declaration changes and stub replacements as violations"></span></label>
<p data-i="해제하면 검토 요청으로 표시합니다. 선택 항목은 한 줄에 하나씩 입력하세요.|Uncheck to request review instead. The fields below are optional. Enter one rule per line."></p>
<div class="sg-grid">
<label for="sgScope"><span data-i="수정 허용 범위|Allowed edits"></span><small data-i="비우면 범위 제한 없음|Leave blank for any file"></small><textarea id="sgScope" rows="2" spellcheck="false" placeholder="app.py:Cart.total"></textarea></label>
<label for="sgImports"><span data-i="금지할 import|Forbidden imports"></span><small data-i="절대 경로 이름 및 하위 모듈|Absolute names and submodules"></small><textarea id="sgImports" rows="2" spellcheck="false" placeholder="package.internal"></textarea></label>
<label for="sgCalls"><span data-i="필수 또는 금지 호출|Required or forbidden calls"></span><small data-i="호출 이름 앞에 !를 붙이면 금지|Prefix a call with ! to forbid it"></small><textarea id="sgCalls" rows="2" spellcheck="false" placeholder="app.py:save -&gt; validate"></textarea></label>
</div>
<p data-i="승인한 시점의 추적 파일을 이 PC에 보관합니다. 편집 후에는 내용을 검토한 뒤 새 기준을 승인하세요. 자동 복구는 하지 않습니다.|Tracked files are stored locally on approval. Review edits before replacing this reference. Structural recovery is always manual."></p>
<div class="row"><button id="sgUpdate" data-i="현재 파일과 규칙 승인|Approve files and rules"></button><button id="sgDisable" class="ghost" data-i="구조 보호 해제|Remove reference"></button></div>
</details>
</section>
"""
SCRIPT = r"""
function dormantLabel(s){
  return !s.discovery.test_files?T('테스트 파일 없음','No test files'):T('실행 꺼짐','Execution off');
}
const structural=(()=>{
  const box=$('structure'), panel=$('sgRules');
  let seal, last;
  const fields=()=>({scope:$('sgScope').value,lock:$('sgLock').checked,imports:$('sgImports').value,calls:$('sgCalls').value});
  const payload=()=>({revision:data.guard.revision,seal:data.structure.seal,consent:true});
  async function approve(){
    if(!data||locked)return;
    const info=data.structure, rules=fields(), body=payload();
    const warning=info.seal?T('현재 편집을 새 기준으로 승인하면 이전 기준은 교체됩니다.','Replace the old reference with the current edits?'):T('현재 구조를 보호 기준으로 저장할까요?','Protect the current structure?');
    if(!confirm(warning+'\n'+data.name+' · '+brief(body.revision)+'\n'+T('추적 파일의 사본을 이 PC에 저장합니다. 테스트 권한은 부여하지 않습니다.','Save a local copy of tracked files. This does not authorize tests.')))return;
    if(await run('structure_accept',{...body,rules},T('구조 보호를 시작했습니다.','Reference saved.')))panel.open=false;
  }
  $('sgAccept').onclick=$('sgUpdate').onclick=approve;
  $('sgSettings').onclick=()=>{panel.open=!panel.open};
  $('sgDisable').onclick=async()=>{
    if(!locked&&confirm(T('구조 보호 기준을 제거할까요? 기존 기능 검사 기록은 유지합니다.','Remove this reference? Functional test history is retained.'))){
      if(await run('structure_disable',payload()))panel.open=false;
    }
  };
  function show(s){
    if(!s)return;
    const x=s.structure, g=s.guard;
    const state=x.state, problems=x.issues||[], targets=x.targets||[];
    const alert=['review','violation','stale','unavailable'].includes(state);
    box.hidden=!(alert||tab==='checksPage'||(tab==='home'&&(state!=='off'||!s.discovery.test_files)));
    if(box.hidden)return;
    box.dataset.tone=alert?(state==='review'?'review':'violation'):state;
    const names={
      off:T('테스트 없이도 코드 구조를 보호하세요','Check Python and JS/TS structure without tests'),
      pending:T('변경된 구조 확인 중…','Checking saved edits…'),
      stale:T('캡슐이 변경됐습니다','Capsule changed'),
      unavailable:T('구조 기준을 확인할 수 없습니다','Reference unavailable'),
      intact:T('검사한 구조 유지 · 동작 미확인','Checked structure intact · behavior unverified'),
      review:T('구조 변경 검토 필요','Review structural changes'),
      violation:T('구조 계약 위반','Structural contract violation')
    };
    const reason={
      removed:T('선언 삭제','Declaration removed'),scope:T('승인 범위 밖의 변경','Outside approved scope'),
      signature:T('선언 또는 타입 필드 변경','Declaration changed'),stub:T('기존 구현이 빈 코드로 바뀜','Implementation replaced with a stub'),
      file_removed:T('파일 삭제','File removed'),protected_file:T('검사 또는 설정 파일 변경','Test or configuration file changed'),
      syntax:T('구문 오류','Syntax error'),parser_unavailable:T('JS·TS 검사기 사용 불가','JS/TS parser unavailable'),
      forbidden_import:T('금지된 모듈 참조','Forbidden import'),missing_call:T('필수 직접 호출 누락','Missing required call'),
      forbidden_call:T('금지된 직접 호출','Forbidden call'),
      forwarding:T('기존 인자 전달 누락','Missing forwarded argument')
    };
    put('sgTitle',names[state]+(problems.length?' · '+problems.length+T('건',problems.length===1?' finding':' findings'):''));
    put('sgDescription',state==='off'?T('저장한 뒤 함수 삭제, 선언 변경, 빈 구현과 구문 오류를 감지합니다.','Detect removed functions, signature changes, empty implementations and syntax errors after saving.'):
      problems.length?(targets.length?T('아래 파일을 복구하거나 편집한 내용을 직접 검토하세요.','Review your changes or restore an affected file below.'):T('안전한 자동 대상을 찾지 못했습니다. 직접 검토하세요.','Review manually. No safe file restore is available.')):
      alert?T('작업 폴더와 승인 기록을 확인하세요.','Inspect the workspace and the approved reference.'):
      state==='pending'?T('저장이 끝나기를 기다리는 중입니다.','Waiting for writes to settle.'):T('지정한 구조 위반이 없습니다. 동작은 기능 검사로 확인하세요.','No specified violations found. Run tests to verify behavior.'));
    put('sgInfo',(x.baseline?T('기준 ','Reference ')+brief(x.baseline)+'  ·  '+T('검사 대상 파일 '+x.files+'개',x.files+(x.files===1?' supported file':' supported files'))+'  ·  ':'')+T('현재 ','Current ')+(brief(g.revision)||'…'));
    if(state==='intact'&&x.changed?.length){
      put('sgDescription',T('변경된 파일 ','Changed files ')+x.changed.join(', ')+T(' · 보호한 구조는 유지됨. 기능 확인이 필요합니다.',' · Protected structure preserved. Verify behavior separately.'));
    }
    if(seal!==x.seal){
      seal=x.seal;
      $('sgLock').checked=x.rules?.lock??true;
      for(const k of ['Scope','Imports','Calls'])$('sg'+k).value=x.rules?.[k.toLowerCase()]||'';
    }
    $('sgAccept').hidden=!!seal;
    $('sgSettings').hidden=!seal;
    $('sgDisable').hidden=!seal;
    const disabled=locked||x.busy||!g.revision||state==='pending';
    for(const id of ['sgUpdate','sgAccept','sgDisable'])$(id).disabled=disabled;
    const mark=JSON.stringify([ko,x,disabled]);
    if(mark===last)return;
    last=mark;
    const list=$('sgFindings');list.replaceChildren();list.hidden=!problems.length;
    const paths=new Map();
    for(const item of problems){
      if(!paths.has(item.path))paths.set(item.path,[]);
      paths.get(item.path).push(item);
    }
    for(const [path,items] of paths){
      const row=el(list,'div','','sg-path pair'),facts=el(row,'div','');
      el(facts,'code',path);
      for(const p of items)el(facts,'p',[reason[p.code],p.symbol,p.line?'L'+p.line:''].filter(Boolean).join(' · '),'sg-fact');
      if(!targets.includes(path))continue;
      const controls=el(row,'div','','row');
      for(const symbol of x.symbol_targets?.[path]||[]){
        const only=el(controls,'button',T('이 함수만 복구','Restore only')+' '+symbol);
        only.disabled=disabled;
        only.onclick=async()=>{
          if(locked||data.structure.revision!==x.revision||data.structure.seal!==x.seal)return;
          const text=T('이 함수 전체를 승인본으로 되돌릴까요? 함수 안의 편집은 교체됩니다.','Restore the approved version of this entire function? Edits inside this function will be replaced.');
          if(confirm(path+' · '+symbol+'\n'+text)){
            await run('structure_restore_symbol',{...payload(),path,symbol},T('함수를 복구하고 구조를 다시 검사했습니다.','Function restored and structure rechecked.'));
          }
        };
      }
      const btn=el(controls,'button',T('이 파일 복구','Restore file'),'sg-restore');
      btn.disabled=disabled;
      btn.onclick=async()=>{
        if(locked||data.structure.revision!==x.revision||data.structure.seal!==x.seal)return;
        if(confirm(path+'\n'+brief(x.revision)+' → '+brief(x.baseline)+'\n'+T('이 파일 전체를 승인 시점으로 되돌릴까요? 같은 파일의 다른 편집도 되돌립니다. 직전 상태를 별도로 보관합니다.','Restore this entire file, including any other edits in it? A pre-restore backup is kept.'))){
          await run('structure_restore',{...payload(),path},T('파일을 복구하고 구조를 다시 검사했습니다.','File restored and structure rechecked.'));
        }
      };
    }
  }
  return {show};
})();
"""
