"""Static local view. Capsule fields are inserted only as text nodes."""
STYLE = """
*{box-sizing:border-box}
:root{--ink:#133731;--mint:#beefac;--edge:#dce5de;--low:#526963;--ok:#11684e;--paper:#f5f7f3}
body{margin:0;background:var(--paper);color:var(--ink);font:15px/1.5 system-ui,sans-serif;word-break:keep-all;overflow-wrap:anywhere}
button,textarea{font:inherit;color:inherit}
button{cursor:pointer;border:1px solid var(--edge);border-radius:9px;background:white;padding:8px 14px;font-weight:650}
button:hover{border-color:#70948a}
button:focus-visible,textarea:focus-visible{outline:3px solid #3c91c0;outline-offset:3px}
header{background:white;border-bottom:1px solid var(--edge)}
nav,main{margin:auto;width:min(1080px,92%)}
nav,.row{display:flex;align-items:center;gap:12px}
nav{min-height:72px}
nav strong{font-size:20px;letter-spacing:.05em}
nav svg{width:34px}
#sync{margin-left:auto;font-size:13px;color:var(--low)}
main{padding:36px 0}
h1,h2,h3,p,ol,dl,dd{margin:0}
h1{font-size:clamp(24px,4vw,38px);letter-spacing:-.035em;line-height:1.22;margin:8px 0}
h2{font-size:19px;letter-spacing:-.02em}
h3{font-size:17px}
small,.small,dt{font-size:13px;color:var(--low)}
.eyebrow{font-size:12px;font-weight:750;letter-spacing:.08em;text-transform:uppercase}
#intro{border-radius:22px;display:grid;grid-template-columns:minmax(0,1fr) auto;gap:30px;align-items:center;padding:32px 38px;color:white;background:#103f36}
#intro .eyebrow{color:var(--mint)}
#goal{color:#dfede7;max-width:64ch;font-size:16px}
#rev{color:#aed0c2;margin-top:18px;font:13px ui-monospace,monospace}
.meter{position:relative;width:148px;aspect-ratio:1;display:grid;place-content:center;text-align:center}
.meter svg{position:absolute;width:100%;transform:rotate(-90deg)}
.meter b{font-size:31px;letter-spacing:-.06em;line-height:1.25;font-variant-numeric:tabular-nums}
.meter span{font-size:13px;color:#ddefe2}
.grid{display:grid;grid-template-columns:minmax(0,1.6fr) minmax(300px,1fr);align-items:start;gap:20px;margin-top:20px}
aside{display:grid;gap:20px;grid-column:2;grid-row:1}
.panel{padding:24px;background:white;border:1px solid var(--edge);border-radius:18px}
#notice{text-align:center;max-width:640px;margin:64px auto}
#notice p,#advice,.small,footer{margin-top:9px;color:var(--low)}
#next h2{margin-top:10px}
#next .eyebrow{color:var(--ok)}
#next.warn{background:#fff7e8;border-color:#eed8ac}
#next.warn .eyebrow{color:#874508}
#copy{background:var(--ink);color:white;margin-top:18px;padding:11px 17px;width:100%;border:0}
#copy:hover{background:#206051}
#feedback{font-size:13px;margin-top:6px}
textarea{width:100%;margin-top:12px;resize:vertical}
dl{margin-top:11px}
dl div{display:flex;align-items:baseline;justify-content:space-between;gap:8px;padding:9px 0;border-bottom:1px solid var(--edge)}
dd{font-weight:700;font-variant-numeric:tabular-nums}
#route .row{justify-content:space-between;flex-wrap:wrap}
ol{list-style:none;margin-top:21px;padding:0}
li{position:relative;padding:0 0 25px 47px}
li:last-child{padding-bottom:0}
li:before{position:absolute;content:"";width:2px;left:15px;top:33px;bottom:1px;background:var(--edge)}
li:last-child:before{display:none}
.point{position:absolute;left:0;top:0;border-radius:50%;width:32px;height:32px;display:grid;place-items:center;font-size:13px;font-weight:700}
.point,.badge{background:#eef2ef;color:var(--low)}
.badge{font-size:12px;font-weight:700;padding:4px 10px;border-radius:9px}
.DONE .point,.DONE .badge{background:#dbf6e4;color:#126347}
.DONE .point{background:#10654b;color:white}
.BLOCKED .point,.BLOCKED .badge{background:#ffebce;color:#894300}
.ACTIVE .point,.ACTIVE .badge,.VERIFYING .point,.VERIFYING .badge,.READY .badge,.READY .point{color:#2258a0;background:#e5f0ff}
li p{margin:6px 0;font-size:15px}
li small{display:block;margin-top:4px}
footer{padding:10px 6px;text-align:center;font-size:13px}
[hidden]{display:none!important}
@media(max-width:760px){
 nav{gap:8px;min-height:64px}
 #sync{font-size:12px;text-align:right}
 nav strong{font-size:17px}
 nav button{font-size:13px;padding:8px}
 main{padding-top:18px}
 .grid,aside{display:contents}
 #view{display:grid;grid-template-columns:minmax(0,1fr);gap:15px}
 #intro,.panel{padding:20px}
 #intro{gap:15px}
 .meter{width:108px}
 .meter b{font-size:23px}
 #usage{order:2}
}
@media(max-width:510px){
 #intro{grid-template-columns:minmax(0,1fr)}
 .meter{width:auto;aspect-ratio:auto;display:flex;align-items:center;gap:10px;text-align:left}
 .meter svg{position:static;width:39px}
 .meter b{font-size:22px}
 #rev{font-size:12px}
 li{padding-left:41px}
}
"""

SCRIPT = r"""
'use strict';
const el = id => document.getElementById(id);
let ko = navigator.language.toLowerCase().startsWith('ko');
const tr = (a,b) => ko ? b : a;
const labels = {
  DONE:['Verified','검증 완료'], BLOCKED:['Blocked','진행 막힘'], READY:['Ready','준비됨'],
  ACTIVE:['Active','진행 중'], VERIFYING:['Verifying','검증 중'], WAITING:['Waiting','선행 단계 대기']
};
const messages = {
  loading:['Reading the capsule…','캡슐을 읽고 있습니다.','',''],
  recovery:['Waiting for a commit','반영 결과 대기 중',
    'Let the current run finish. If it stopped mid-commit, review the recovery guide before resuming.',
    '실행이 끝날 때까지 기다리세요. 반영 중 중단됐다면 다시 시작하기 전에 복구 안내를 확인하세요.'],
  stale:['Source changed','소스가 변경되었습니다',
    'The files differ from the recorded revision. Review the changes and verify the new revision before relying on prior results.',
    '현재 파일이 기록된 버전과 다릅니다. 변경 내용을 검토하고 새 버전을 검증한 뒤에 이전 결과를 사용하세요.'],
  offline:['Board disconnected','연결이 끊겼습니다',
    'Retrying automatically. If the server stopped, restart the board and open its new private link.',
    '자동으로 다시 연결합니다. 서버가 종료됐다면 현황판을 다시 시작하고 새 전용 링크를 여세요.'],
  unavailable:['Capsule unavailable','캡슐을 읽을 수 없습니다',
    'Retrying automatically. Check the capsule if this persists. Restart the board if the database was replaced.',
    '자동으로 다시 확인합니다. 문제가 계속되면 캡슐을 확인하세요. 데이터베이스가 교체됐다면 현황판을 다시 시작하세요.']
};
let data = {state:'loading'}, checked = '', handoff = '';
function text(id, value){el(id).textContent=value}
function add(parent, tag, value, cls=''){
  const child=document.createElement(tag);
  child.className=cls;
  child.textContent=value;
  parent.append(child);
  return child;
}
function render(){
  document.documentElement.lang = ko ? 'ko' : 'en';
  text('language', tr('한국어','English'));
  text('sync',tr('Local · ','로컬 · ')+(checked || tr('Connecting','연결 중')));
  text('foot',tr('Read only · Refreshes every 3 seconds while visible · Shows recorded results. No tests run here.',
                 '읽기 전용 · 화면이 보일 때 3초마다 갱신 · 기록된 결과만 표시하며 직접 검사하지 않습니다.'));
  const valid=data.state==='current';
  el('view').hidden=!valid;
  el('notice').hidden=valid;
  el('fallback').hidden=true;
  el('fallback').value=handoff='';
  text('feedback','');
  if(!valid){
    const [a,b,c,d]=messages[data.state];
    text('problem',tr(a,b));
    text('help',tr(c,d));
    return;
  }
  const {steps,done,total,blocked,name,goal,revision,plan,usage}=data;
  const focus=steps.find(s=>s.id===data.focus);
  text('heading',tr('Project goal','프로젝트 목표'));
  text('name',name);
  text('goal',goal || tr('No project goal recorded. See the step goals below.','전체 목표가 등록되지 않았습니다. 아래 단계별 목표를 확인하세요.'));
  text('rev',tr('Source ','소스 ')+revision.slice(0,12)+tr(' · Plan ',' · 계획 ')+plan.slice(0,8));
  el('arc').setAttribute('stroke-dasharray',(100*done/total)+' 100');
  text('count',done+' / '+total);
  text('verified',tr('Verified steps','검증 완료 단계'));
  text('roadmap',tr('Roadmap','로드맵'));
  text('pending',tr('Blocked ','진행 막힘 ')+blocked+tr(' · Remaining ',' · 남은 단계 ')+(total-done));
  text('criteria',tr('Checks are listed as planned counts per step.','검사 수는 각 단계에 지정된 항목 수입니다.'));
  const list=el('steps');
  list.replaceChildren();
  steps.forEach((s,i)=>{
    const li=add(list,'li','',s.status);
    add(li,'span',s.status==='DONE'?'✓':i+1,'point');
    const row=add(li,'div','','row');
    add(row,'h3',s.id);
    add(row,'span',tr(...labels[s.status]),'badge');
    add(li,'p',s.goal);
    add(li,'small',tr('Checks ','검사 ')+s.checks+tr(' · Model attempts ',' · 모델 시도 ')+s.attempts);
    if(s.requires.length) add(li,'small',tr('Requires ','선행 단계 ')+s.requires.join(', '));
  });
  const actions={
    BLOCKED:tr('Inspect the failure locally and resolve the blocker before retrying. Preserve all passing checks.',
               '로컬에서 실패 원인을 확인하고 문제를 해결한 뒤 다시 시도하세요. 이미 통과한 검사를 유지하세요.'),
    READY:tr('Review this step and its acceptance checks before starting.',
             '시작하기 전에 이 단계의 목표와 통과 조건을 확인하세요.'),
    ACTIVE:tr('Check whether the run is still active before starting another.',
              '새 실행을 시작하기 전에 기존 작업이 진행 중인지 확인하세요.'),
    VERIFYING:tr('Wait for a recorded result. If interrupted, inspect the last run before resuming.',
                 '검증 결과가 기록되기를 기다리세요. 중단됐다면 재개 전에 마지막 실행을 확인하세요.'),
    DONE:tr('All planned steps have recorded passes for this project. Review the final changes before release.',
            '계획한 모든 단계의 통과 기록이 있습니다. 배포 전에 최종 변경 내용을 검토하세요.')
  };
  const active=focus?focus.status:'DONE';
  el('next').classList.toggle('warn',active==='BLOCKED');
  text('action',tr('Next action','다음 작업')+(focus?' · '+focus.id:''));
  text('task',focus?focus.goal:tr('Roadmap complete','로드맵 완료'));
  text('advice',actions[active]);
  text('calls',tr('Recorded usage','기록된 사용량'));
  const metrics=el('metrics');
  metrics.replaceChildren();
  for(const [label,n] of [
    [tr('Requests attempted','요청 시도'),usage.calls],
    [tr('Input tokens','입력 토큰'),usage.input_tokens],
    [tr('Output tokens','출력 토큰'),usage.output_tokens],
    [tr('Incomplete usage records','사용량 미확인 요청'),usage.unknown_usage_calls]
  ]){
    const row=add(metrics,'div','');
    add(row,'dt',label);
    add(row,'dd',n.toLocaleString());
  }
  text('unknown',usage.unknown_usage_calls?tr('Token counts are partial.','일부 토큰만 집계했습니다.'):'');
  text('copy',tr('Copy handoff','인계 내용 복사'));
  text('privacy',tr('Includes local project text. Review before sharing.','프로젝트 내용이 포함됩니다. 공유 전에 확인하세요.'));
  handoff=tr('VCPN · Recorded project data. Confirm the source, plan and checks locally before continuing.',
             'VCPN · 프로젝트 기록입니다. 계속하기 전에 소스, 계획, 검사를 로컬에서 대조하세요.')+'\n'+
    JSON.stringify({project:name,goal,revision,plan,done,total,blocked,focus:focus||null,
                    verified:steps.filter(s=>s.status==='DONE').map(s=>s.id),
                    remaining:steps.filter(s=>s.status!=='DONE').map(s=>s.id)},null,2)+'\n'+actions[active];
}
el('language').onclick=()=>{ko=!ko;render()};
el('copy').onclick=async()=>{
  const value=handoff;
  if(!value)return;
  try{
    await navigator.clipboard.writeText(value);
    if(value===handoff)text('feedback',tr('Copied','복사했습니다.'));
  }catch{
    if(value!==handoff)return;
    const box=el('fallback');
    box.hidden=false;
    box.value=value;
    box.select();
    text('feedback',tr('Copy the selected text manually.','선택된 내용을 직접 복사하세요.'));
  }
};
let timer, busy=false;
async function poll(){
  clearTimeout(timer);
  if(document.hidden || busy)return;
  busy=true;
  const controller=new AbortController();
  const limit=setTimeout(()=>controller.abort(),12000);
  let next;
  try{
    const res=await fetch('status',{credentials:'omit',cache:'no-store',redirect:'error',signal:controller.signal});
    next=res.ok?await res.json():{state:'unavailable'};
  }catch{next={state:'offline'}}
  finally{clearTimeout(limit);busy=false}
  checked=new Date().toLocaleTimeString();
  if(JSON.stringify(next)!==JSON.stringify(data)){
    data=next;
    render();
  }else text('sync',tr('Local · ','로컬 · ')+checked);
  timer=setTimeout(poll,3000);
}
document.addEventListener('visibilitychange',poll);
render();
poll();
"""

PAGE = f"""<!doctype html>
<html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>VCPN · Project board</title>
<style>{STYLE}</style>
</head><body>
<header><nav>
<svg viewBox="0 0 36 36" aria-hidden="true">
<rect width="36" height="36" rx="10" fill="#103f36"/>
<path d="M8 11l9 15L28 9" stroke="#beefac" stroke-width="4" fill="none" stroke-linejoin="round"/>
<circle cx="28" cy="9" r="4" fill="#fff"/></svg>
<strong>VCPN</strong><span id="sync"></span><button id="language"></button>
</nav></header>
<main>
<noscript>Enable JavaScript to read local progress. 현황판을 보려면 자바스크립트를 켜세요.</noscript>
<section class="panel" id="notice" role="status" hidden><h2 id="problem"></h2><p id="help"></p></section>
<div id="view" hidden>
<section id="intro">
<div><div class="eyebrow" id="heading"></div><h1 id="name"></h1><p id="goal"></p><div id="rev"></div></div>
<div class="meter" aria-live="polite">
<svg viewBox="0 0 120 120" aria-hidden="true" fill="none" stroke-width="9">
<circle cx="60" cy="60" r="54" stroke="#36665c"/>
<circle cx="60" cy="60" r="54" pathLength="100" stroke="#beefac" id="arc"/></svg>
<b id="count"></b><span id="verified"></span>
</div></section>
<div class="grid">
<aside>
<section class="panel" id="next">
<div class="eyebrow" id="action"></div><h2 id="task"></h2><p id="advice"></p>
<button id="copy"></button><p id="privacy" class="small"></p><p id="feedback" role="status"></p>
<textarea readonly hidden id="fallback" rows="6" aria-labelledby="copy"></textarea>
</section>
<section class="panel" id="usage">
<h2 id="calls"></h2><dl id="metrics"></dl><p id="unknown" class="small"></p>
</section>
</aside>
<section class="panel" id="route">
<div class="row"><h2 id="roadmap"></h2><small id="pending"></small></div>
<p id="criteria" class="small"></p><ol id="steps"></ol>
</section>
</div>
</div>
<footer id="foot"></footer>
</main><script>{SCRIPT}</script>
</body></html>""".encode("utf-8")
