"""Project console. Static HTML/CSS and scripts are covered by the console CSP."""
from . import _connections_page as devices
from . import _structure_page as structure

STYLE = devices.STYLE + structure.STYLE + """
:root{color-scheme:dark;--bg:#0a101a;--ink:#eff4ff;--sub:#9daec4;--line:#263449;--line-hi:#427067;--glass-hi:#131f30;--holo:#61e1c4;--cyan:#65c7ff;--rose:#ff98a1}
*{box-sizing:border-box}
[hidden]{display:none!important}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.55 'Segoe UI','Malgun Gothic',system-ui,sans-serif;word-break:keep-all;overflow-wrap:anywhere}
h1,h2,h3,p{margin:0}h1{font-size:clamp(22px,2.5vw,30px);letter-spacing:-.04em;line-height:1.35}
h2{font-size:17px;letter-spacing:-.02em}h3{font-size:15px}p,small{color:var(--sub);font-size:13px}small{font-size:12px}
button,input,textarea,select{font:inherit;color:inherit;border:1px solid #34465e;border-radius:9px;background:#152234;padding:10px 13px;max-width:100%}
button{font-size:13px;font-weight:600;cursor:pointer;transition:background .15s,border-color .15s}
button:enabled:hover{background:#22364e;border-color:#5b7692}
button:disabled{cursor:default;opacity:.55}button:focus-visible,textarea:focus,input:focus,select:focus,summary:focus-visible{outline:2px solid var(--holo);outline-offset:3px}
button.primary{background:#64e3c3;color:#03251f;border-color:transparent;font-weight:700}
button.primary:enabled:hover{background:#91f5d9}
button.ghost,header button{background:transparent;border-color:transparent;color:#b2c4da}
button.text{background:none;border:0;color:var(--holo);padding:6px}
input:not([type=checkbox]),textarea{width:100%;display:block;margin:7px 0 16px;background:#0b1420}
textarea{resize:vertical;min-height:80px;line-height:1.65}
textarea::placeholder,input::placeholder{color:#8497ad}
input[type=checkbox]{width:18px;height:18px;margin:0;accent-color:#64e3c3}
input.switch{appearance:none;width:40px;height:23px;border:1px solid #435470;background:#27364b;border-radius:14px;position:relative;padding:0;cursor:pointer;flex-shrink:0}
input.switch:after{content:'';position:absolute;width:15px;height:15px;top:3px;left:4px;border-radius:50%;background:#e6effa;transition:transform .14s}
input.switch:checked{background:#16907e;border-color:#6eebcf}input.switch:checked:after{transform:translateX(16px)}
label{color:#d8e4f5;font-weight:600;font-size:13px}summary{cursor:pointer;color:#afc4dc}
.row,.pair,.tabs,.live,.brand,.heading,.stepbar,.rail,.heading>div,.cta,.project-line{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.pair,.heading{justify-content:space-between}.space{margin-top:15px}
header{display:flex;align-items:center;justify-content:space-between;gap:20px;min-height:70px;padding:12px max(4vw,20px);border-bottom:1px solid var(--line);background:#0d1521}
.brand strong{font-size:21px;letter-spacing:-.04em}.brand small{color:#8497ad}
.tabs{gap:4px}.tabs button{padding:9px 15px;font-size:14px}.tabs .active{background:#1a2c3b;color:#7aebcd}
.live{color:var(--holo);font-size:12px;gap:7px}.dot{height:7px;width:7px;background:currentColor;border-radius:9px;box-shadow:0 0 0 4px #64e3c312}
#stop{border-color:var(--line);font-size:12px;padding:7px 10px}
main{max-width:1140px;margin:auto;padding:28px 30px 18px}
.heading{margin:0 0 22px}.heading>div{min-width:0;flex:1;flex-wrap:nowrap}
.folder{height:38px;width:38px;flex-shrink:0;border-radius:10px;background:#172b40;color:#80c4ff;display:grid;place-items:center}
#name{font-size:18px;letter-spacing:-.02em}#path{font-size:12px;direction:rtl;text-align:left;max-width:min(54vw,610px);white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
#place{min-width:0}.eyebrow{font-size:11px;letter-spacing:.15em;font-weight:700;color:var(--holo)}
.stepbar{margin:0 0 20px;gap:8px;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));border-radius:14px;background:#101b2a;border:1px solid var(--line);padding:6px}
.stepbar button{border:1px solid transparent;background:transparent;display:flex;align-items:center;justify-content:center;gap:11px;color:var(--sub);padding:11px;font-size:14px}
.stepbar i{font:600 12px/24px 'Segoe UI',sans-serif;border-radius:50%;width:24px;height:24px;background:#233347;color:#b9c8de}
.stepbar .active{color:#e7fff8;background:#1e383b;border-color:#295650}
.stepbar .active i{background:var(--holo);color:#112d2b}
.grid,.strip{display:grid;gap:18px;align-items:start;grid-template-columns:repeat(2,minmax(0,1fr))}
#introGrid,#checksPage,#ask{grid-template-columns:minmax(0,1.55fr) minmax(280px,1fr)}
.card,.tile,#alert,.warn{border:1px solid var(--line);border-radius:17px;background:#111c2b;padding:23px;min-width:0}
.card+.card{margin-top:16px}.card h2+p,.card h1+p,.card h3+p{margin-top:7px}
.welcome{display:flex;align-items:center;justify-content:space-between;position:relative;isolation:isolate;overflow:hidden;background:linear-gradient(105deg,#14283a,#11283a 55%,#124044);border:1px solid #264659;border-radius:17px;padding:26px 30px;margin-bottom:18px}
.welcome .words{max-width:72%}.welcome h1{margin:8px 0 6px}.welcome p{color:#b4cad9;font-size:14px}
.welcome>svg{position:absolute;z-index:-1;right:0;top:0;height:100%;width:36%;pointer-events:none}
#notes label{font-size:15px}#notes details{border-top:1px solid var(--line);padding-top:15px}#notes summary{font-size:13px}
.cta{justify-content:flex-end;margin-top:21px}.cta button{min-width:116px}
.panel-copy{margin-top:12px;line-height:1.7}.line{border-top:1px solid var(--line);margin-top:14px;padding-top:14px}
.tag{padding:4px 10px;font-size:12px;font-weight:600;border-radius:20px;background:#102e32;color:var(--holo);border:1px solid #24524c}
.quiet{color:#ffcf85;background:#352b20;border-color:#5e4a2d}
.strip{grid-template-columns:repeat(3,minmax(0,1fr));margin-bottom:18px;gap:14px;align-items:stretch}
.tile{padding:16px 20px}.tile b{display:block;font-size:17px;margin:5px 0}.tile p{font-size:12px}
.stats{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin-top:17px}
.stats b{display:block;font-size:25px;font-variant-numeric:tabular-nums;letter-spacing:-.03em}.stats #lost{color:var(--rose)}.stats #passed{color:var(--holo)}
#goalText{font-size:17px;white-space:pre-wrap;margin:12px 0 5px}progress{width:100%;accent-color:var(--holo)}
.log{max-height:270px;overflow:auto}.log>div{border-top:1px solid var(--line);margin-top:10px;padding-top:10px;display:grid;grid-template-columns:70px 1fr;font-size:13px}
time{font-variant-numeric:tabular-nums;font-size:12px;color:#89c6de}.log small{display:block}
.warn,#alert{background:#351e2b;border-color:#834456;color:#ffbec5;margin-bottom:16px;padding:15px}
#alert button{border-color:#a45960;background:#592e3c}
#toast{position:fixed;z-index:12;bottom:25px;left:50%;transform:translateX(-50%);background:#203847;color:#e9fcff;border:1px solid #45717c;padding:13px 22px;border-radius:13px;box-shadow:0 10px 25px #0006;max-width:90vw}
#deviceOverview,#showProjectLinks{width:100%;margin-top:10px}
.device-pick .device-idle{background:#202c3d;color:#c6d2e3;border-color:#38465d}
#deviceOverview:not(:disabled){background:#1a3539;color:var(--holo);border:1px solid #426461}
#devices .summary{position:sticky;top:12px}#devices #deviceList details:not(.row){margin:12px 0 5px;padding-top:10px}
#devices .device-group+.card{margin-top:0}
#devices .device-pick{grid-template-columns:19px minmax(0,1fr) auto}
#devices .device-pick .tag{grid-column:3}
#devices .device-group h2:before{box-shadow:none}
#deviceReviewOpen:not(:disabled){flex:1}
#testIntro{margin:10px 0 18px}#checkChoice{margin-bottom:20px}
#checksPage .primary,#ask .primary{padding:11px 18px}
#answerPanel{grid-column:1/-1;margin:0}#answer{white-space:pre-wrap;line-height:1.8;margin:12px 0 4px;color:#e1eaf8;user-select:text}
#questionForm select{width:100%;margin:6px 0 15px}
#questionForm .pair select{width:auto}
#questionForm textarea{min-height:130px}
#nextBox{border-left:3px solid var(--holo);margin-bottom:17px}
#nextBox>div{max-width:74%}
#handoff{margin:15px 0 0;line-height:1.8}
footer{border-top:1px solid var(--line);margin-top:24px;padding:15px 0;color:#8497ac;font-size:12px}
#expertLine{margin-top:8px}
@media(max-width:930px){header{gap:10px;flex-wrap:wrap;padding:10px 18px}.brand small{display:none}main{padding:18px}.tabs button{font-size:13px;padding:8px}.welcome{padding:22px}.welcome .words{max-width:80%}#devices .summary{position:static}}
@media(max-width:760px){.tabs{order:3;flex-basis:100%}.tabs button{flex:1}#introGrid,#ask,#checksPage,.grid,.strip{grid-template-columns:1fr}.strip{gap:9px}.tile{padding:12px 16px}.tile b{display:inline;margin-left:12px;font-size:14px}.stepbar{gap:2px;padding:4px}.stepbar button{font-size:12px;gap:6px;padding:9px 2px}.card{padding:17px}.welcome>svg{opacity:.22;width:60%}.welcome .words{max-width:100%}.heading{gap:8px}.grid{gap:14px}.stepbar i{width:20px;height:20px;line-height:20px}.live{display:none}#nextBox>div{max-width:100%}#path{max-width:52vw}.brand strong{font-size:18px}.cta button{flex:1;min-width:0}header .row{gap:3px}#lang{padding:7px}.card+.card{margin-top:12px}#devices:has(.device-pick input:checked){padding-bottom:78px}}
@media(max-height:780px) and (min-width:761px){
header{min-height:54px;padding-top:8px;padding-bottom:8px}main{padding-top:14px}
.heading{margin-bottom:14px}.stepbar{margin-bottom:14px}.stepbar button{padding:7px 10px}
.welcome{padding:16px 24px;margin-bottom:14px}.welcome h1{font-size:23px}
.card{padding:18px}#notes textarea{min-height:65px;height:74px}.cta{margin-top:14px}}
@media(max-width:420px){.stepbar i{display:none}main{padding:15px 12px}.stepbar button{font-size:12px}.tabs button{padding:9px 3px}.welcome{padding:19px}.stats b{font-size:20px}.heading{align-items:start}.heading button{padding:7px 9px}}
"""

# Waypoints on the workspace map are decorative, not a simulated completion chart.
MAP = """
<svg viewBox="0 0 350 158" fill="none" preserveAspectRatio="xMidYMid slice" aria-hidden="true">
<defs><pattern width="18" height="18" patternUnits="userSpaceOnUse" id="mesh"><circle cx="1" cy="1" r=".9" fill="#77c9ca" opacity=".27"/></pattern>
<linearGradient id="sea" x2="1" y2="1"><stop stop-color="#6ff2d2"/><stop offset="1" stop-color="#318fab"/></linearGradient></defs>
<path d="M0 0H350V158H0Z" fill="url(#mesh)"/>
<g stroke="#60b8b6" opacity=".22"><path d="M9 164C64 84 44 52 122 40S229 37 222 -10M26 167C87 97 59 68 127 52S244 55 236 -11M43 169C102 119 73 79 137 64S264 79 252 -12M121 170C174 120 228 173 264 122S270 56 360 19M143 184C203 138 248 188 280 131S299 68 362 42M191 177C257 174 269 180 301 124S317 93 366 60"/></g>
<path d="M55 129C81 105 70 82 116 90S162 137 197 106S216 45 267 45" stroke="#6bead3" stroke-width="2" stroke-linecap="round" stroke-dasharray="4 6"/>
<g fill="#0c2232" stroke="#9ff9e2" stroke-width="3"><circle cx="55" cy="129" r="5"/><circle cx="116" cy="90" r="5"/><circle cx="197" cy="106" r="5"/></g>
<circle cx="267" cy="45" r="37" fill="#103c4d" stroke="#42858f"/><circle cx="267" cy="45" r="29" fill="#17394a" stroke="#43757b"/>
<path d="M285 26 274 65 264 49 248 41Z" fill="url(#sea)"/><path d="M285 26 264 49 248 41Z" fill="#cdfdf4"/>
</svg>
"""

HTML = """
<header>
<div class="brand"><svg width="32" height="32" viewBox="0 0 36 36" aria-hidden="true"><rect x="1" y="1" width="34" height="34" rx="11" fill="#193939" stroke="#34685f"/><path d="M8 11L17 26L28 9" stroke="#61e1c4" stroke-width="4" fill="none" stroke-linecap="round" stroke-linejoin="round"/><circle cx="28" cy="9" r="3.5" fill="#cefbee"/></svg>
<strong>VCPN</strong><small>0.1.0a13.dev19</small></div>
<nav class="tabs"><button data-tab="home" data-i="현황판|Overview"></button><button data-tab="ask" data-i="AI에게 질문|Ask AI"></button><button id="settingsTab" data-i="프로젝트 설정|Project setup"></button></nav>
<div class="row"><span class="live"><i class="dot"></i><span id="sync">…</span></span><button id="lang">English</button><button id="stop" data-i="종료|Stop"></button></div>
</header>
<main>
<div class="heading"><div>
<div class="folder"><svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 5a1 1 0 0 1 1-1h5l2 3h9a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1Z M3 10h18" stroke="currentColor" stroke-width="1.7" fill="none"/></svg></div>
<div id="place"><b id="name">VCPN</b><p id="path"></p></div></div>
<button id="discover" data-i="다시 찾기|Scan again" hidden></button></div>
<div id="alert" class="pair" role="alert" hidden><b id="issue"></b><button id="restore" data-i="마지막 정상 상태로 복구|Restore passing files"></button></div>
""" + structure.HTML + """
<div class="stepbar" id="setupSteps" hidden>
<button data-tab="memory"><i>1</i><span data-i="프로젝트 목표|Project"></span></button>
<button data-tab="devices"><i>2</i><span data-i="사용할 도구|Tools"></span></button>
<button data-tab="checksPage"><i>3</i><span data-i="첫 검사와 보호|Checks"></span></button>
</div>
<div id="memory" hidden>
<section class="welcome"><div class="words"><div class="eyebrow">VCPN &nbsp; / &nbsp; PROJECT GUIDE</div>
<h1 id="welcomeTitle"></h1>
<p data-i="이 폴더에 목표를 기록해 두세요. 작업을 다시 열 때 어디까지 확인했는지 이어서 볼 수 있어요.|Give this folder a goal. When you return, see what was checked and where to pick up."></p></div>
""" + MAP + """
</section>
<div class="grid" id="introGrid">
<section class="card">
<form id="notes"><label for="goal" data-i="이번에 무엇을 만들고 싶으세요?|What are you building?"></label>
<textarea rows="3" id="goal"></textarea>
<details id="extraNotes"><summary data-i="지켜야 할 규칙과 결정 추가 (선택)|Add decisions and constraints (optional)"></summary>
<label class="space" for="notesText" data-i="다음 작업에도 기억할 내용|Notes to carry forward"></label><textarea rows="4" id="notesText"></textarea></details>
<p id="noteScope" class="space"></p><p class="space" data-i="목표와 메모는 이 PC에 저장됩니다. 비밀번호나 비공개 검사 내용은 입력하지 마세요.|Notes stay on this PC. Leave out passwords and private test data."></p>
<div class="cta"><button class="ghost" type="button" id="later" data-i="나중에 설정|Skip for now"></button><button class="primary" data-i="저장하고 도구 선택 →|Save and choose tools →"></button></div>
</form></section>
<aside><section class="card">
<div class="pair"><h2 data-i="폴더 확인|Folder review"></h2><span class="tag" data-i="등록됨|Registered"></span></div>
<p id="scanSummary" class="panel-copy"></p><div class="line pair"><span data-i="파일 변경 감지|File watch"></span><b id="quickWatch"></b></div>
<div class="line pair"><span data-i="자동 검사|Automatic checks"></span><b id="quickAuto"></b></div>
<div class="line pair"><span data-i="AI에 목표 전달|Send goal to AI"></span><b id="quickShare"></b></div>
<p class="space" data-i="폴더 등록만으로 테스트를 실행하거나 앱 설정을 바꾸지 않습니다.|Registering a folder alone never runs tests or changes other apps."></p></section>
<details id="morePlan" class="space"><summary data-i="개발 계획과 검증 기록|Plan and verification history"></summary><div id="capsule" class="space"></div></details>
</aside></div></div>
""" + devices.HTML + """
<div id="expertLine" hidden><button class="text" id="advanced" data-i="고급 연결 설정 열기|Advanced connections"></button></div>
<div id="checksPage" class="grid" hidden>
<section class="card">
<h2 data-i="기존 기능이 그대로 작동하는지 확인하세요|Check existing features"></h2>
<p id="testIntro"></p>
<div id="checkChoice">
<div class="pair"><label for="suggested" data-i="검사 방법|Test runner"></label><select id="suggested"><option>unittest</option><option>pytest</option></select></div>
<p id="runnerTip" class="space"></p>
<label class="line pair"><span data-i="파일이 바뀔 때마다 자동 검사|Run after file changes"></span><input type="checkbox" class="switch" id="easyAuto"></label>
<p class="space" data-i="신뢰하는 폴더에서만 허용하세요. 검사는 내 계정으로 실행되며 파일과 네트워크에 접근할 수 있습니다.|Only allow trusted code. Tests run as you and can access files and the network."></p>
</div>
<div class="cta"><button class="ghost" id="watchOnly"></button><button class="primary" id="firstRun"></button></div>
<details class="line" id="guardMore"><summary data-i="고급 설정 · 격리 검사 및 자동 복구|Advanced · Isolation and automatic restore"></summary>
<form id="checks">
<div class="pair line"><label for="mode" data-i="실행 환경|Execution"></label><select id="mode"><option value="off" data-i="감시만|Watch only"></option><option value="local" data-i="신뢰한 로컬|Trusted local"></option><option value="hyperv">Hyper-V</option></select></div>
<div class="pair line"><label for="framework" data-i="검사 도구|Runner"></label><select id="framework"><option>unittest</option><option>pytest</option></select></div>
<label class="pair line"><span data-i="변경 시 자동 검사|Test after changes"></span><input id="auto" class="switch" type="checkbox"></label>
<div class="pair line"><label for="policy" data-i="회귀 대응|On regression"></label><select id="policy"><option value="warn" data-i="경고만|Warn only"></option><option value="restore" data-i="자동 원복|Auto-restore"></option></select></div>
<p data-i="로컬 검사는 현재 사용자 권한으로 실행됩니다. 신뢰할 수 없는 코드에는 격리 환경을 사용하세요.|Local checks run with your user permissions. Use isolation for untrusted code."></p>
<div class="row space"><button class="primary" data-i="보호 설정 적용|Apply guard"></button></div>
</form>
</details>
</section>
<aside class="card"><div class="pair"><h2 data-i="보호 상태|Protection"></h2><span class="tag" id="setupGuard"></span></div>
<p class="panel-copy" id="protectNow"></p><p class="line" data-i="모두 통과하면 정상 상태를 저장합니다. 이후 검사에서 문제가 생기면 변경 내용을 확인하고 직접 복구할 수 있어요.|A passing run saves a snapshot. If a later check fails, review the change before restoring."></p>
<button id="finish" class="space" data-i="현황판 보기 →|View overview →"></button></aside></div>

<div id="home" hidden>
<div id="nextBox" class="card pair"><div><h2 id="nextTitle"></h2><p id="nextDetail"></p></div><button class="primary" id="nextAction"></button></div>
<div class="strip">
<div class="tile"><small data-i="내 컴퓨터의 AI|Local AI"></small><b id="proxy"></b><p id="proxyDetail"></p></div>
<div class="tile"><small data-i="파일 변경 감지|File watch"></small><b id="watch"></b><p id="watchDetail"></p></div>
<div class="tile"><small data-i="코딩 앱|Coding apps"></small><b id="hosts"></b><p id="hostDetail"></p></div>
</div>
<div class="grid"><div>
<section class="card"><div class="pair"><h2 data-i="기능 테스트|Functional tests"></h2><span id="status" class="tag"></span></div>
<div class="stats">
<div><small data-i="통과|Passed"></small><b id="passed"></b></div>
<div><small data-i="전체 검사|Checks"></small><b id="total"></b></div>
<div><small data-i="이전 통과 손실|Lost passes"></small><b id="lost"></b></div></div>
<p class="space" id="tests"></p><p id="revision"></p>
<div class="row space"><button id="run" data-i="지금 검사|Check now"></button><button id="manageChecks" data-i="보호 설정|Manage checks"></button></div></section>
<section class="card"><div class="pair"><h2 data-i="프로젝트 목표|Project goal"></h2><button id="edit" data-i="편집|Edit"></button></div>
<div id="goalText"></div><p id="step"></p><progress id="meter" max="1" value="0"></progress><p id="proof"></p></section>
<section class="card" id="agentsCard"><div class="pair"><h2 data-i="코딩 앱에서 이어가기|Continue in your app"></h2><button id="manageTools" data-i="도구 선택|Tools"></button></div><p id="agentsHelp"></p><p id="handoff"></p><button class="space" id="copyHandoff" data-i="요청 문장 복사|Copy request"></button></section>
</div><div>
<section class="card"><div class="pair"><h2 data-i="이번 세션 사용량|Session usage"></h2><span id="busy" class="tag"></span></div>
<div class="stats"><div><small data-i="요청|Requests"></small><b id="requests"></b></div><div><small data-i="입력 토큰|Input tokens"></small><b id="input"></b></div><div><small data-i="출력 토큰|Output tokens"></small><b id="output"></b></div></div>
<p id="meterNote" class="space"></p><p id="recent"></p></section>
<section class="card"><div class="pair"><h2 data-i="진행 기록|Activity"></h2><small data-i="최신순|Latest first"></small></div><div class="log" id="log"></div></section>

</div></div></div>
<div id="ask" class="grid" hidden>
<section class="card">
<div class="pair"><h2 data-i="내 컴퓨터의 AI에게 질문|Ask a local model"></h2><button id="pickAI" data-i="연결 관리|Connections"></button></div>
<p id="modelHint" class="panel-copy" role="status"></p>
<form id="questionForm" hidden>
<label for="askEngine" data-i="연결된 AI|Connected service"></label><select id="askEngine"></select>
<label for="model" data-i="사용할 모델|Model"></label><select id="model"></select>
<label for="question" data-i="한 번에 한 질문씩 보낼 수 있어요|Ask one question at a time"></label>
<textarea rows="4" id="question" required></textarea>
<div class="pair"><button type="button" id="examplePrompt" data-i="예시 질문 넣기|Try a sample question"></button><button class="primary" id="sendQuestion" data-i="질문 보내기 →|Send question →"></button></div></form>
<p class="space" data-i="보내기를 누를 때만 모델을 호출합니다. 이전 대화는 보내지 않으며 답변으로 파일을 변경하지 않습니다.|Only Send calls a model. Past turns are excluded. Replies never edit files."></p>
</section>
<aside>
<section class="card"><h2 data-i="프로젝트 정보|Project information"></h2><p id="askGoal" class="panel-copy"></p>

<div class="pair line"><label for="inject" data-i="프로젝트 정보 공유|Share project context"></label><select id="inject"><option value="auto" data-i="관련 질문만 자동|Automatic for related questions"></option><option value="on" data-i="항상 공유|Always share"></option><option value="off" data-i="공유 안 함|Never share"></option></select></div>
<label class="pair line"><span data-i="승인된 Python·JS·TS 코드의 저장 후 진단 공유|Share saved Python and JS/TS diagnostics"></span><input type="checkbox" class="switch" id="chatDiagnostics"></label>
<div class="pair line"><label for="strength" data-i="공유 범위|Share"></label><select id="strength"><option value="minimal" data-i="최소|Minimal"></option><option value="standard" data-i="표준|Standard"></option><option value="strict" data-i="엄격|Strict"></option></select></div>
<p data-i="최소는 목표와 제약, 표준은 결정과 현재 작업, 엄격은 실패 유형과 검사 현황까지 공유합니다. 변경은 다음 요청부터 적용됩니다.|Minimal shares goals and constraints. Standard adds decisions and the current task. Strict adds failure class and check counts. Changes affect the next request."></p>
<p id="shareState" class="line"></p>
</section></aside>
<section id="answerPanel" class="card" hidden><div class="pair"><h2 data-i="응답|Response"></h2><button id="clearAnswer" data-i="지우기|Clear"></button></div><p id="answerState" role="status"></p><div id="answer"></div></section>
</div>
<div id="link" hidden><div class="row"><button id="backToTools" data-i="← 도구 선택|← Choose tools"></button><p data-i="다른 앱에 주소를 직접 입력하거나 이 폴더에만 별도 설정할 때 사용합니다.|Use only for custom endpoints or a folder-specific setup."></p></div>
<div class="grid space">
<div><section class="card"><h2 data-i="로컬 엔진 연결|Local engine"></h2><p data-i="본인이 관리하는 로컬 서버만 연결하세요. 응답 확인만으로 소유권을 증명할 수 없습니다.|Select an engine you control. A response alone cannot establish ownership."></p>
<form id="engine"><div id="engines" class="row"></div>
<label for="origin" data-i="엔진 주소|Upstream origin"></label>
<input id="origin" placeholder="http://127.0.0.1:11434" required>
<div class="row"><button class="primary" data-i="프록시 연결|Connect proxy"></button><button type="button" id="disable" data-i="연결 해제|Stop proxy"></button></div></form>
<div id="access" hidden>
<p class="space" data-i="도구의 OpenAI 호환 주소로 아래 값을 사용하세요. Ollama 기본 API에는 /v1을 빼세요.|Use this OpenAI-compatible base URL. Remove /v1 for native Ollama."></p>
<input readonly id="base"><button id="key" data-i="프로젝트 API 키 복사|Copy project API key"></button>
<p class="space" data-i="이 키는 VCPN에만 사용합니다. 다른 앱에 저장한 주소와 키는 직접 되돌려야 합니다.|Use this key only with VCPN. Restore manually entered addresses and keys in the client yourself."></p>
</div></section>
</div>
<section class="card"><h2 data-i="에이전트 연결|Agent connections"></h2>
<p data-i="프로젝트 설정을 백업하고 VCPN 항목만 추가합니다. 등록 후 앱에서 승인 또는 재시작이 필요할 수 있습니다.|Back up project settings and add one VCPN entry. The app may require approval or a restart."></p>
<label class="row space"><input type="checkbox" id="share"><span data-i="새 연결에 목표와 작업 정보 공유 허용|Share task details with new connections"></span></label>
<div id="clients"></div>
<p class="space" data-i="다른 MCP 앱은 아래 명령을 등록하세요. 등록과 실제 통신은 별도로 표시합니다.|Register this command in other MCP apps. Registration and contact are shown separately."></p><input id="manual" readonly>
</section>
</div></div>
<footer data-i="이 PC에서 실행 중 · 창을 닫아도 파일 감지가 계속됩니다. 멈추려면 종료를 누르세요.|Running locally · Closing the window keeps file watch active. Choose Stop to end it."></footer>
</main>
<div id="toast" role="status" hidden></div>
"""

SCRIPT = r"""
'use strict';
const $=id=>document.getElementById(id), put=(id,s)=>{$(id).textContent=s??'—'};
let ko=navigator.language.startsWith('ko'), data, tab='home', timer, locked=false, refreshing=false, closed=false;
const T=(a,b)=>ko?a:b, num=n=>n==null?'—':n.toLocaleString(), brief=s=>s?s.slice(0,10):'—';
const stateName=k=>({idle:'대기',watching:'감시 중',pending:'검사 대기',checking:'검사 중',changed:'변경 감지',regression:'회귀 감지',passed:'모두 통과',unavailable:'검사 불가',failed:'실패',restored:'원복 완료',error:'오류'})[k];
function el(parent,tag,text,cls=''){let n=document.createElement(tag);n.className=cls;n.textContent=text??'';parent.append(n);return n}
function notify(text){put('toast',text);$('toast').hidden=false;clearTimeout(timer);timer=setTimeout(()=>$('toast').hidden=true,5200)}

function page(key){
  const changed=tab!==key;
  if(tab==='devices'&&changed)connections.leave();
  tab=key;
  structural.show(data);
  const setup=!['home','ask'].includes(tab);
  $('setupSteps').hidden=!setup;
  $('settingsTab').classList.toggle('active',setup);
  $('settingsTab').setAttribute('aria-pressed',String(setup));
  $('link').hidden=key!=='link';
  $('expertLine').hidden=key!=='devices';
  $('discover').hidden=!['devices','checksPage'].includes(key);
  document.querySelectorAll('[data-tab]').forEach(n=>{
    const on=n.dataset.tab===key;
    n.classList.toggle('active',on);n.setAttribute('aria-pressed',String(on));$(n.dataset.tab).hidden=!on;
  });
  if(key==='devices' && data)connections.open();
  if(key==='ask'&&changed&&data)journey.loadEngines();
  if(changed)window.scrollTo(0,0);
}
function language(){
  document.documentElement.lang=ko?'ko':'en';
  document.querySelectorAll('[data-i]').forEach(n=>n.textContent=n.dataset.i.split('|')[ko?0:1]);
  put('lang',ko?'English':'한국어');
  if($('home').parentNode.inert)return offlineLabels();
  connections.translate();
  if(data)render(data,false);
}
function offlineLabels(){
  put('sync',T('연결 끊김','Disconnected'));
  put('issue',T('상태를 확인할 수 없습니다. 콘솔이 켜져 있는지 확인하세요.','Status unavailable. Check the local service.'));
}
async function request(action, fields={}){
  const res=await fetch('api',{method:'POST',headers:{'Content-Type':'application/json','X-VCPN':'local'},body:JSON.stringify({action,...fields}),cache:'no-store'});
  if(action==='listen'&&res.ok)return res;
  const obj=await res.json();if(!res.ok)throw new Error(obj.error||'Unavailable');
  return obj;
}
let version=0;
async function refresh(reset=false){
  if(closed||refreshing&&!reset)return;
  const tag=++version;refreshing=true;
  try{
    let s=await request('status');
    if(closed||tag!==version)return;
    let first=!data;
    data=s;
    $('home').parentNode.inert=false;
    render(s,reset||first);
    if(first && location.hash==='#setup' && !s.config.goal && !s.capsule.objective && s.guard.mode==='off')page('memory');
  }catch(e){
    if(closed||tag!==version)return;
    offlineLabels();
    $('structure').hidden=true;
    $('home').parentNode.inert=true;
    connections.offline();
    for(let key of ['home','link','ask','memory','checksPage','devices','setupSteps','expertLine'])$(key).hidden=true;
    $('alert').hidden=false;$('restore').hidden=true;
  }finally{if(tag===version)refreshing=false}
}
async function run(op,args={},msg){
  if(locked||closed)return;
  locked=true;
  for(const id of ['nextAction','firstRun','run','restore','sendQuestion'])$(id).disabled=true;
  try{
    await request(op,args);
    if(op==='stop'){closed=true;document.body.replaceChildren();el(document.body,'main',T('서비스를 종료했습니다. 이 창을 닫으세요.','Service stopped. You can close this window.'));return}
    if(['engine','disable','connect','disconnect','discover'].includes(op))connections.invalidate();
    await refresh(true);
    notify(msg||T('적용했습니다.','Saved.'));return true;
  }catch(e){notify(e.message);await refresh(true)}
  finally{
    locked=false;
    if(!closed&&data){journey.render(data,false);structural.show(data)}
  }
}
function render(s,reset){
  const g=s.guard,c=s.config,a=s.activity,cap=s.capsule,next=cap.next,live=a.active,latest=live[live.length-1]||a.last;
  put('sync',T('이 PC에서 실행 중','Local session'));
  put('name',s.name);put('path',c.root);
  put('proxy',s.proxy?'127.0.0.1:'+s.proxy:T('연결 대기','Inactive'));
  put('proxyDetail',!s.proxy?T('엔진 연결에서 시작','Select a local engine'):c.upstream+' · '+T('요청 성공 ','Completed ')+a.completed);
  put('watch',g.running?T('감시 중','Watching'):T('대기','Idle'));
  put('watchDetail',g.mode==='off'?T('자동 실행 안 함','No execution'):[g.mode,g.framework,g.automatic?T('자동','auto'):T('수동','manual')].join(' · '));
  const registered=[...s.clients.filter(i=>i.registered),...(s.profiles||[])];
  put('hosts',registered.length+T('개 등록',' registered'));
  put('hostDetail',T('도구 호출 ','Tool calls from ')+registered.filter(i=>i.seen?.stage==='requested').length+' · '+registered.map(i=>i.label).join(', '));
  connections.sessions(s.profiles||[]);
  put('goalText',c.goal||cap.objective||T('목표를 기록해 다음 작업에 이어가세요.','Save a goal for your next session.'));
  put('step',next?next.id+' · '+next.goal:cap.state==='stale'?T('캡슐과 현재 소스가 다르거나 기록을 확인할 수 없습니다.','Capsule stale or unavailable.'):T('검사 결과와 캡슐 완료 기록은 별도입니다.','Test outcomes and verified plan steps are separate.'));
  $('meter').hidden=!cap.total;
  if(cap.total){$('meter').max=cap.total;$('meter').value=cap.done}
  put('proof',cap.total?T('검증된 단계 ','Verified steps ')+cap.done+' / '+cap.total+'  ·  '+T('차단 ','Blocked ')+cap.blocked:
      T('현재 파일 기준 · 별도 완료 판정 없음','Workspace only · no plan credit'));
  put('status',ko?stateName(g.state)||g.state:g.state);
  $('status').classList.toggle('quiet',g.state!=='passed'&&g.state!=='restored');
  if(g.mode==='off')put('status',dormantLabel(s));
  for(let k of ['passed','total','lost'])put(k,num(g[k]));
  put('revision',T('현재 ','Current ')+brief(g.revision)+'   ·   '+T('정상 기준 ','Passing ')+brief(g.baseline));
  const d=s.discovery;
  put('tests',T('검사 파일 ','Test files ')+d.test_files+' · unittest '+d.unittest+' · pytest '+d.pytest+(d.pytest_available?'':T(' (미설치)',' (not installed)')));
  const showIssue=g.can_rollback||['regression','failed','unavailable','error'].includes(g.state);
  $('alert').hidden=!showIssue;
  $('restore').hidden=!g.can_rollback;
  const reasons={checks_changed:T('검사 파일이 바뀌어 기존 기준을 확인할 수 없습니다.','The saved tests have changed.'),no_tests:T('실행할 검사를 찾지 못했습니다.','No runnable checks found.'),test_runner:T('검사 도구와 의존성을 확인하세요.','Check your runner and dependencies.')};
  reasons.structure_review=T('구조 계약을 먼저 확인하세요. 통과 기준을 갱신하지 않았습니다.','Review structure first. The passing snapshot was not updated.');
  const detail=g.reason?' · '+(reasons[g.reason]||g.reason):'';
  put('issue',(g.lost?T('기존에 통과한 검사 '+g.lost+'건이 실패했습니다.','Previously passing checks lost: '+g.lost):
      (ko?stateName(g.state):g.state))+detail);
  structural.show(s);
  document.title=(g.lost||s.structure.issues?.length?'⚠ ':'')+'VCPN · '+s.name;
  $('run').disabled=g.mode==='off'||g.state==='checking';
  put('requests',num(a.requests));
  put('busy',live.length?T('생성 중 ','Running ')+live.length:T('대기','Idle'));
  for(let k of ['input','output']){
    let key=k+'_tokens', n=a[key]+live.reduce((sum,v)=>sum+(v[key]||0),0);
    put(k,a.requests && (n||!a.unknown&&!live.length)?num(n):'—');
  }
  put('meterNote',T('문맥 삽입 ','Context added ')+a.injected+' · '+T('코드 블록 ','Code blocks ')+(a.code_blocks+live.reduce((v,i)=>v+(i.code_blocks||0),0))+' · '+T('사용량 미확인 ','Usage missing ')+a.unknown+' · '+T('오류 ','Errors ')+a.errors);
  put('recent',latest?[latest.route,latest.outcome,latest.seconds!=null?latest.seconds+'s':'',latest.output_tokens==null?'':latest.output_tokens+' tok'].filter(Boolean).join(' · '):T('이 창과 연결 주소로 보낸 요청만 집계합니다.','Includes requests from this window and linked endpoints only.'));
  put('noteScope',(c.separate_notes?T('기존 콘솔 메모는 에이전트와 분리됩니다.','Existing console notes are separate from agent memory.'):c.shared_memory?T('등록한 에이전트와 공유 중','Shared with the registered agent'):'')+(c.next_task?T(' · 다음 작업 ',' · Next task ')+c.next_task:''));
  if(!journey.dirty() && (reset||$('notes').dataset.version!==c.memory_version)){
    $('notes').dataset.version=c.memory_version;
    $('goal').value=c.goal;
    $('notesText').value=c.decisions;
  }
  if(reset){
    $('mode').value=c.mode;$('framework').value=c.framework;$('auto').checked=c.automatic;
    $('policy').value=c.auto_rollback?'restore':'warn';
    $('origin').value=c.upstream||s.probe[0]?.origin||'';
    $('strength').value=c.strength;
    $('inject').value=c.context_mode;
  }
  $('inject').disabled=!s.proxy;$('strength').disabled=!s.proxy;
  $('chatDiagnostics').checked=!!s.proxy&&c.context_mode!=='off'&&!!c.chat_diagnostics;
  $('chatDiagnostics').disabled=!s.proxy||c.context_mode==='off';
  $('disable').disabled=!s.proxy;
  $('access').hidden=!s.proxy;$('base').value=s.proxy?'http://127.0.0.1:'+s.proxy+'/v1':'';
  $('engines').replaceChildren();
  for(let item of s.probe){let b=el($('engines'),'button',item.label+' · '+item.origin.split(':').pop());b.type='button';b.onclick=()=>$('origin').value=item.origin}
  $('manual').value=s.capsule.state==='current'?'vcpn --project "'+c.root+'" mcp':T('수동 MCP 명령은 .vcpn 캡슐이 필요합니다.','Manual MCP requires a .vcpn capsule.');
  $('clients').replaceChildren();
  for(let item of s.clients){
    let row=el($('clients'),'div','','pair line'), desc=el(row,'div');
    el(desc,'b',item.label+' · '+(item.registered?T('등록','registered'):item.status!=='available'?item.status:item.detected?T('탐지','detected'):T('미확인','unknown')));
    el(desc,'p',item.path);
    if(item.registered)el(desc,'p',item.share_task?T('작업 공유 허용','Task sharing allowed'):T('진행만 공유','Progress only'));
    if(item.seen)el(desc,'p',item.seen.stage+' · '+new Date(item.seen.at*1000).toLocaleString());
    let b=el(row,'button',item.registered?T('해제','Disconnect'):T('등록','Register'));
    b.disabled=!item.registered && item.status!=='available';
    b.onclick=()=>{
      let share=$('share').checked;
      if(confirm(item.label+' · '+item.path+'\n'+(item.registered?T('VCPN 등록을 되돌릴까요?','Restore the managed entry?'):T('프로젝트 설정에 추가할까요? 앱의 PATH에 vcpn이 필요합니다.','Add to project settings? The app needs vcpn on its PATH.')+(share?T('\n목표와 결정, 검사 이름이 공유됩니다.','\nIncludes goals, decisions and check names.'):''))))
        run(item.registered?'disconnect':'connect',{id:item.id,share_task:share,consent:true});
    };
  }
  $('log').replaceChildren();
  for(let e of a.events){
    let row=el($('log'),'div');el(row,'time',new Date(e.at*1000).toLocaleTimeString('en-GB'));
    const kind=e.kind.startsWith('watch.')?stateName(e.kind.slice(6)):
      ({'service.ready':'폴더 감지 시작','mcp.requested':'앱에서 진행 상황 확인','mcp.initialized':'앱 연결 확인','relay_request':'AI 요청','relay_response':'AI 응답','watch.passed':'검사 통과'})[e.kind];
    const sgEvent={'console.structure_accept':T('구조 기준 승인','Reference approved'),
      'console.structure_restore':T('파일 복구 및 구조 재검사','File restored and structure rechecked'),
      'console.structure_restore_symbol':T('함수 복구 및 구조 재검사','Function restored and structure rechecked'),
      'console.structure_disable':T('구조 보호 해제','Reference removed'),
      'structure.violation':T('구조 계약 위반','Structural violation'),
      'structure.review':T('구조 변경 검토','Review changes'),
      'structure.intact':T('구조 계약 유지','Structure intact'),
      'structure.pending':T('구조 확인 중','Comparing structure')}[e.kind];
    const msg=el(row,'span',sgEvent||ko&&kind||e.kind.replaceAll('_',' ').replaceAll('.',' · '));
    el(msg,'small',[e.client,e.route,e.outcome,e.reason,e.lost?T('손실 ','Lost ')+e.lost:'',e.output_tokens==null?'':e.output_tokens+' tok',e.injected?T('문맥 포함','Context added'):''].filter(Boolean).join(' · '));
  }
  $('capsule').replaceChildren();
  el($('capsule'),'p',cap.state);
  if(cap.objective)el($('capsule'),'h3',cap.objective);
  if(next){el($('capsule'),'p',next.file+' · '+next.symbol);el($('capsule'),'b',next.goal)}
  for(let v of cap.invariants||[])el($('capsule'),'p',v);
  for(let v of next?.decisions||[])el($('capsule'),'p',v.name+' · '+v.text);
  if(cap.state==='workspace')el($('capsule'),'p',T('이곳의 목표와 메모만 사용합니다. CLI에서 start로 계획을 추가할 수 있습니다.','Using workspace notes. Add a plan with the start command.'));
  journey.render(s,reset);page(tab);
}
document.querySelectorAll('[data-tab]').forEach(n=>n.onclick=()=>journey.goto(n.dataset.tab));
$('edit').onclick=()=>page('memory');
$('lang').onclick=()=>{ko=!ko;language()};
$('stop').onclick=()=>{if(confirm(T('프록시와 파일 감시를 종료할까요?','Stop the proxy and file watcher?')))run('stop')};
$('discover').onclick=async()=>{await run('discover',{},T('로컬 탐색 완료','Local scan complete'));if(tab==='devices')connections.open()};
$('engine').onsubmit=e=>{
  e.preventDefault();
  let upstream=$('origin').value.trim();
  if(confirm(upstream+'\n'+T('외부로 전달하지 않는 로컬 엔진을 연결합니다. 자동 모드는 관련 질문에 프로젝트 정보와 저장 진단을 공유합니다. 연결할까요?','This local engine does not forward data externally. Automatic mode shares project context and saved diagnostics on related questions. Connect?')))
    run('engine',{upstream,trust:true});
};
$('disable').onclick=()=>run('disable');
$('key').onclick=async()=>{
  try{
    let r=await request('key');
    try{await navigator.clipboard.writeText(r.key);notify(T('비공개 키를 복사했습니다.','Private key copied.'))}
    catch{prompt(T('로컬 도구에만 복사하세요.','Copy to a local client only.'),r.key)}
  }catch(e){notify(e.message)}
};
$('inject').onchange=$('strength').onchange=()=>run('context',{mode:$('inject').value,strength:$('strength').value});
$('chatDiagnostics').onchange=()=>{
  const enabled=$('chatDiagnostics').checked;
  if(enabled&&!confirm(T('승인된 로컬 모델에 수정 위치와 제한된 승인 식을 공유할까요?','Share changed locations and limited approved expressions with the connected local models?'))){
    $('chatDiagnostics').checked=false;
    return;
  }
  run('chat_diagnostics',{enabled,consent:enabled});
};
$('checks').onsubmit=e=>{
  e.preventDefault();
  let mode=$('mode').value,framework=$('framework').value,automatic=mode!=='off'&&$('auto').checked;
  let restore=automatic&&$('policy').value==='restore';
  if(!data)return;
  let trust=false;
  if(mode==='local'&&(data.config.mode!=='local'||data.config.framework!==framework)){
    trust=confirm(data.config.root+'\n'+framework+'\n'+T('이 프로젝트와 이후 편집을 신뢰합니까? 테스트는 내 계정 권한으로 파일, 네트워크와 인증 정보에 접근할 수 있습니다. 승인은 해제할 때까지 유지됩니다.','Trust this project and future edits? Tests run under your account and can access files, credentials and network. Consent persists until revoked.'));
    if(!trust){render(data,true);return}
  }
  if(restore&&!confirm(T('기존 통과를 잃으면 검증한 파일 내용으로 자동 복구할까요? 복구 전 사본은 별도 보존됩니다.','Automatically replace regressed files with the last verified contents? A pre-restore copy is kept.'))){render(data,true);return}
  run('watch',{mode,framework,automatic,auto_rollback:restore,trust,consent:restore});
};
$('run').onclick=()=>run('check',{},T('검사 요청됨','Check queued'));
$('restore').onclick=()=>{
  let g=data.guard;
  if(g.can_rollback&&confirm(brief(g.revision)+' → '+brief(g.baseline)+'\n'+T('수정한 파일을 마지막 정상 상태로 복구할까요?','Restore files to their last verified state?')))
    run('rollback',{revision:g.revision,consent:true});
};
async function follow(){
  while(!closed){
    try{
      const response=await request('listen'),reader=response.body.getReader();
      while(!closed){let item=await reader.read();if(item.done)break;if(!document.hidden)await refresh()}
    }catch(e){await refresh();await new Promise(resolve=>setTimeout(resolve,3000))}
  }
}
document.addEventListener('visibilitychange',()=>{if(!document.hidden)refresh()});
""" + devices.SCRIPT + r"""

const journey=(()=>{
  let route='',loading=0,pending=false, draft=false, activeEngines=[];
  const onOff=v=>v?T('켜짐','On'):T('꺼짐','Off');
  function goto(k){
    if(!data||locked||tab!==k && !canLeave())return;
    page(k);window.scrollTo(0,0);
  }
  function canLeave(){
    if(tab==='memory'&&draft&&data){
      if(!confirm(T('저장하지 않은 목표와 메모를 버릴까요?','Discard unsaved changes to your notes?')))return false;
      draft=false;$('notes').dataset.version=data.config.memory_version;$('goal').value=data.config.goal;$('notesText').value=data.config.decisions;
    }
    return true
  }
  function questionError(e){
    const tips={
      'Connect a local engine first.':'사용할 AI를 먼저 연결하세요.',
      'Enter a question.':'질문을 입력하세요.',
      'Select an available local model.':'목록에서 사용 가능한 모델을 다시 선택하세요.',
      'Could not read the local model list.':'모델 목록을 읽지 못했습니다. 연결을 다시 확인하세요.',
      'No text answer received. Check the model and try again.':'답변을 받지 못했습니다. 모델 상태를 확인하세요.',
      'Local engine unavailable. Check the connection and model.':'응답이 없습니다. 연결과 모델을 확인하고 다시 시도하세요.'
    };
    return ko&&tips[e.message]||e.message;
  }
  function ready(){
    $('sendQuestion').disabled=pending||!$('model').value||!$('question').value.trim()||locked;
    $('model').disabled=pending||!$('model').value;$('askEngine').disabled=pending;
    $('examplePrompt').disabled=pending;$('question').readOnly=pending;
  }
  async function catalog(){
    const engine=$('askEngine').value, n=++loading;
    $('model').replaceChildren();ready();
    if(!engine)return;
    put('modelHint',T('모델 목록을 불러오는 중…','Loading models…'));
    try{
      const r=await request('local_models',{engine});
      if(n!==loading)return;
      for(const m of r.models)$('model').add(new Option(m,m));
      put('modelHint',r.models.length?'':T('로컬 모델을 찾지 못했습니다. 앱에서 모델을 준비하고 연결을 확인하세요.','No local model found. Make one available and reconnect.'));
    }catch(e){if(n===loading)put('modelHint',questionError(e))}
    finally{ready()}
  }
  function linkState(report){
    if(!report)return;
    activeEngines=report.items.filter(i=>i.kind==='engine'&&i.endpoint&&i.status!=='conflict');
    const id=JSON.stringify(activeEngines.map(i=>[i.id,i.endpoint]));
    if(route===id)return;
    route=id;loading++;
    $('askEngine').replaceChildren();
    for(const i of activeEngines)$('askEngine').add(new Option(i.label,i.id));
    if(activeEngines.some(i=>i.id===report.active))$('askEngine').value=report.active;
    $('questionForm').hidden=!activeEngines.length;
    if(!activeEngines.length)put('modelHint',T('도구 선택에서 이 PC의 AI를 연결하세요. 주소나 키를 복사할 필요가 없어요.','Select a local AI in Tools. No address or key to copy.'));
    else if(tab==='ask')catalog();
  }
  async function loadEngines(){
    if(pending)return;
    if(!data.engine_count){
      linkState({items:[]});return;
    }
    try{
      const r=await request('devices');
      route='';linkState(r);
    }catch(e){linkState({items:[]});put('modelHint',questionError(e))}
  }
  function tip(){
    if(!data)return;
    const missing=$('suggested').value==='pytest'&&!data.discovery.pytest_available;
    $('firstRun').disabled=locked||missing||['pending','checking'].includes(data.guard.state);
    put('runnerTip',missing?T('이 환경에는 pytest가 없습니다. 프로젝트에서 쓰는 Python 환경에 VCPN과 pytest를 함께 설치하세요.','Install VCPN and pytest in the same Python environment as your project.'):
      T('직접 허용하기 전에는 프로젝트 코드를 실행하지 않습니다.','Project code stays idle until approved.'));
  }
  function renderJourney(s,reset){
    const g=s.guard,d=s.discovery,c=s.config,goal=c.goal||s.capsule.objective;
    const regs=[...s.clients.filter(i=>i.registered),...s.profiles].filter(i=>!i.project_override);
    const asked=regs.filter(i=>i.seen?.stage==='requested').map(i=>i.label);
    $('path').title=c.root;$('path').hidden=c.root===s.name;
    $('goal').placeholder=T('예를 들어, 기존 주문을 유지하면서 배송비 계산을 개선하고 싶어요.','For example, improve shipping fees while keeping existing orders valid.');
    $('question').placeholder=T('프로젝트에서 도움이 필요한 내용을 적어주세요.','What do you need help with?');
    $('run').disabled=locked||g.mode==='off'||['pending','checking'].includes(g.state);
    $('restore').disabled=locked||!g.can_rollback;
    $('nextAction').disabled=locked;
    put('welcomeTitle',goal?T('어떤 목표를 이어갈까요?','Review your project goal'):T('이 프로젝트의 목표부터 정해 볼까요?','What is the goal of this project?'));
    put('scanSummary',d.test_files?T('검사 파일 '+d.test_files+'개를 찾았습니다.','Found '+d.test_files+' test files.'):T('아직 검사 파일이 없어요. 목표를 기록하고 AI를 사용할 수 있습니다.','No tests found yet. You can still save a goal and use a local model.'));
    put('quickWatch',onOff(g.running));put('quickAuto',onOff(g.automatic));put('quickShare',onOff(c.context_mode!=='off'&&s.engines_confirmed));
    $('morePlan').hidden=s.capsule.state==='workspace';
    if(reset){
      $('suggested').value=c.framework;
      $('easyAuto').checked=c.automatic;
      if(c.decisions)$('extraNotes').open=true;
    }
    $('checkChoice').hidden=!d.test_files||c.mode==='hyperv';
    $('firstRun').hidden=!d.test_files;
    $('watchOnly').hidden=c.mode!=='off';
    put('watchOnly',T('변경만 감지','Watch only'));
    put('firstRun',c.mode==='off'?T('권한 확인 후 첫 검사','Review and run checks'):T('검사 실행','Run checks'));
    tip();
    put('testIntro',$('scanSummary').textContent+(d.test_files?T(' 모두 통과하면 복구 기준으로 저장합니다.',' A passing run creates a restore point.'):T(' 검사 파일을 추가하면 다시 찾기를 누르세요.',' Scan again after adding tests.')));
    put('setupGuard',c.mode==='off'?dormantLabel(s):$('status').textContent);
    put('protectNow',c.mode==='off'?T('기능 검사는 꺼져 있습니다. 구조 보호는 별도로 사용할 수 있어요.','Tests are off. Structural protection is available separately.'):
      (c.framework+' · '+(c.automatic?T('변경 시 자동 검사','Automatic checks'):T('수동 검사','Manual checks'))));
    put('proxy',s.engine_count?s.engine_count+T('개 연결',' connected'):s.proxy?T('직접 연결','Custom connection'):T('연결 안 됨','Not connected'));
    put('proxyDetail',s.proxy?T('이번 세션 완료 요청 ','Requests completed ')+s.activity.completed:T('선택 사항','Optional'));
    put('watchDetail',c.mode==='off'?(s.structure.seal?T('구조 보호 · 기능 테스트 꺼짐','Structure on · Tests off'):T('기능 테스트 꺼짐','Functional tests off')):$('protectNow').textContent);
    put('hosts',regs.length+T('개 등록',' registered'));
    put('hostDetail',asked.length?T('도구 사용 확인 · ','Tool used · ')+asked.join(', '):regs.length?T('이 폴더에서 호출 대기','No tool call for this folder yet'):T('필요할 때 연결하세요.','Connect whenever needed.'));
    put('agentsHelp',asked.length?T('이 프로젝트의 진행 정보를 읽었습니다.','Progress was read for this project.'):regs.length?T('등록한 앱에서 이 폴더를 다시 열고 아래처럼 요청하세요.','Reopen this folder in the registered app and paste the request below.'):T('코딩 앱에 진행 상황을 공유할 수 있어요.','Share progress with a coding app.'));
    $('handoff').hidden=$('copyHandoff').hidden=!regs.length;
    put('handoff',T('VCPN의 vcpn_progress로 이 폴더의 최근 검사 결과와 새로 실패한 항목 수를 알려줘.','Use vcpn_progress to report the latest check results and lost passes for this folder.'));
    const failed=['failed','unavailable','error','regression'].includes(g.state);
    const waiting=['checking','pending'].includes(g.state);
    const go=(title,desc,action,cb)=>{
      put('nextTitle',title);put('nextDetail',desc);put('nextAction',action);$('nextAction').hidden=!cb;$('nextAction').onclick=cb||null;
    };
    $('nextBox').hidden=g.mode==='off'&&!d.test_files&&s.structure.state!=='off';
    if(failed)go(T('검사 결과를 확인하세요','Review the check results'),g.can_rollback?T('위에서 정상 상태로 복구할 수 있어요.','The restore action above is available.'):T('코드와 검사 환경을 확인한 뒤 다시 실행하세요.','Review the edits and test runner, then try again.'),T('보호 설정','Check settings'),()=>goto('checksPage'));
    else if(waiting)go(T('현재 파일을 검사하고 있습니다…','Checking your files…'),T('결과가 나오면 이 화면에 표시합니다.','Results will appear here.'),'');
    else if(g.state==='restored')go(T('파일을 복구했습니다','Files restored'),T('표시된 수치는 저장한 기록입니다. 새 검사로 확인하세요.','Counts show the saved snapshot. Run a fresh check.'),T('다시 검사','Recheck'),()=>$('run').click());
    else if(g.state==='passed')go(T('모든 검사를 통과했습니다','All checks passed'),T('정상 상태를 보관했습니다. 다음 변경과 비교할 수 있어요.','A snapshot is ready to compare against your next edit.'),s.engine_count?T('AI에게 질문','Ask AI'):T('도구 선택','Tools'),()=>goto(s.engine_count?'ask':'devices'));
    else if(g.mode!=='off')go(T('현재 파일을 확인해 보세요','Check the current revision'),T('편집한 내용을 검사하고 정상 상태를 저장하세요.','Verify your changes and save a restore point.'),T('검사 실행','Check now'),()=>$('run').click());
    else if(d.test_files)go(T('첫 검사로 복구 기준을 남기세요','Save a restore point'),$('scanSummary').textContent,T('첫 검사 설정','Set up checks'),()=>goto('checksPage'));
    else go(T('파일 변경을 지켜보고 있습니다','Watching your workspace'),$('scanSummary').textContent,s.engine_count?T('AI에게 질문','Ask AI'):T('도구 선택','Tools'),()=>goto(s.engine_count?'ask':'devices'));
    if(!s.engine_count&&activeEngines.length)linkState({items:[]});
    put('askGoal',goal||T('아직 프로젝트 목표를 기록하지 않았습니다.','No project goal saved.'));
    put('shareState',!s.proxy||c.context_mode==='off'?T('현재는 질문만 전송하며 위 목표를 함께 보내지 않습니다.','Only your question is sent. The goal is excluded.'):T('자동 모드에서는 이 프로젝트와 관련된 질문에만 보냅니다.','Automatic mode sends context only with project-related questions.'));
    $('inject').value=c.context_mode;$('strength').value=c.strength;
    $('auto').disabled=$('mode').value==='off';
    ready();
  }
  $('suggested').onchange=tip;
  $('settingsTab').onclick=()=>goto('memory');
  $('manageTools').onclick=$('pickAI').onclick=$('backToTools').onclick=()=>goto('devices');
  $('manageChecks').onclick=()=>goto('checksPage');
  $('advanced').onclick=()=>goto('link');
  $('finish').onclick=$('watchOnly').onclick=()=>goto('home');
  $('notes').oninput=()=>{draft=true};
  $('later').onclick=()=>goto('devices');
  $('notes').onsubmit=async e=>{
    e.preventDefault();if(!data||locked)return;
    const share=data.config.shared_memory;
    if(share&&!confirm(T('등록된 에이전트에도 이 목표와 메모를 공유할까요?','Share these notes and goal with the registered agent?')))return;
    const values={goal:$('goal').value,decisions:$('notesText').value,share,memory_version:$('notes').dataset.version};
    if(await run('memory',values,T('이 폴더의 목표와 메모를 저장했습니다.','Saved for this folder.'))){draft=false;$('notes').dataset.version=data.config.memory_version;goto('devices')}
  };
  $('copyHandoff').onclick=async()=>{
    try{await navigator.clipboard.writeText($('handoff').textContent);notify(T('요청을 복사했습니다.','Request copied.'))}
    catch{notify(T('문장을 선택해 복사하세요.','Select and copy the request.'))}
  };
  $('firstRun').onclick=async()=>{
    if(locked||!data)return;
    const c=data.config,framework=$('suggested').value,automatic=$('easyAuto').checked;
    if(c.mode!=='hyperv'&&(c.mode==='off'||c.framework!==framework||c.automatic!==automatic)){
      const trust=c.mode==='off'||c.framework!==framework;
      if(trust&&!confirm(c.root+'\n'+framework+'\n'+T('이 폴더의 코드와 이후 편집을 신뢰하고 검사를 허용할까요? 내 권한으로 파일, 네트워크, 인증 정보에 접근할 수 있습니다.','Trust this folder and later edits? Tests can access your files, network and credentials.')+'\n'+(automatic?T('이후 변경 시 자동으로 실행됩니다.','Run automatically after changes.'):T('직접 실행할 때만 검사합니다.','Checks run on request only.'))))return;
      if(c.auto_rollback&&!confirm(T('이 설정은 자동 복구를 끕니다. 계속할까요?','This will disable automatic restore. Continue?')))return;
      if(!await run('watch',{mode:'local',framework,automatic,auto_rollback:false,consent:false,trust}))return;
      if(automatic){goto('home');return}
    }
    if(await run('check',{},T('검사를 시작했습니다.','Check requested.')))goto('home');
  };
  $('askEngine').onchange=catalog;
  $('question').oninput=ready;
  $('examplePrompt').onclick=()=>{
    $('question').value=data.config.context_mode!=='off'?T('현재 프로젝트 목표를 요약하고, 다음 변경 전에 확인할 한 가지를 제안해 줘.','Summarize the project goal and suggest one check before my next edit.'):T('수정한 뒤 기존 기능이 깨지지 않았는지 어떻게 확인하면 좋을까?','How can I check that an edit did not break earlier features?');
    ready();$('question').focus()
  };
  $('clearAnswer').onclick=()=>{put('answer','');$('answerPanel').hidden=true};
  $('questionForm').onsubmit=async e=>{
    e.preventDefault();if(pending||locked||!$('model').value||!$('question').value.trim())return;
    const model=$('model').value;
    pending=true;ready();$('clearAnswer').disabled=true;$('answerPanel').hidden=false;
    put('answer','');put('answerState',model+' · '+T('답변을 기다리고 있습니다…','Waiting for a reply…'));
    $('answerPanel').scrollIntoView({block:'nearest'});
    try{
      const result=await request('local_question',{engine:$('askEngine').value,model,prompt:$('question').value});
      put('answerState',model+' · '+(result.complete?T('응답 완료','Complete'):T('미완료 · 답변이 중간에 끝났습니다.','Incomplete reply')));
      put('answer',result.answer);
    }catch(e){put('answerState',questionError(e))}
    finally{pending=false;$('clearAnswer').disabled=false;ready();await refresh()}
  };
  return {linkState,render:renderJourney,goto,loadEngines,dirty:()=>draft};
})();

$('mode').onchange=()=>{$('auto').disabled=$('mode').value==='off'};
""" + structure.SCRIPT + r"""
language();page(location.hash==='#devices'?'devices':'home');refresh(true).then(follow);
"""
PAGE = ("""<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>VCPN · Console</title><style>""" + STYLE + '</style></head><body>' + HTML +
        '<script>' + SCRIPT + '</script></body></html>').encode()
