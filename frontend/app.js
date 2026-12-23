'use strict';
const $=id=>document.getElementById(id), preview=window.KRIKBUZZ_PREVIEW===true;
const esc=x=>String(x??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const set=(id,v)=>$(id).textContent=v, dataKey=preview?'krikbuzz-preview':'krikbuzz-server';
const getStore=(key,fallback)=>{try{return JSON.parse(localStorage.getItem(dataKey+':'+key))??fallback}catch{return fallback}};
const save=(key,value)=>{try{localStorage.setItem(dataKey+':'+key,JSON.stringify(value))}catch{}};
const Teams={IND:{name:'India',flag:'🇮🇳',players:['Rohit Sharma','Shubman Gill','Virat Kohli','Suryakumar Yadav','Hardik Pandya','Ravindra Jadeja','Rishabh Pant','Axar Patel','Kuldeep Yadav','Jasprit Bumrah','Mohammed Siraj']},AUS:{name:'Australia',flag:'🇦🇺',players:['Travis Head','David Warner','Mitchell Marsh','Glenn Maxwell','Marcus Stoinis','Matthew Wade','Tim David','Pat Cummins','Mitchell Starc','Adam Zampa','Josh Hazlewood']}};
let oversMax=5, score=null, history=[], seq=0, currentTarget={innings:1,over:0}, chosen=null,user=getStore('user',null),token=getStore('token',null),predictions=getStore('predictions',{}),leader=[],messages=[], ws=null, reconnect=null, woke=false, aiMode='rules', alertOn=false, authMode='login', summary=null, summarySeq=0, summarySource='rules', summaryInnings=0, pushSubscribed=false;
let liveConnection=preview, snapshotTime=0, offlineReady=false;
const buckets=['0-5','6-10','11+'];
const pointBucket=n=>n<=5?'0-5':n<=10?'6-10':'11+';
const keyFor=t=>t.innings+':'+t.over;
const overs=n=>Math.floor(n/6)+'.'+n%6;
const cls=b=>b.wicket?'wicket':b.extra?'extra':b.runs===6?'six':b.runs===4?'four':'';
const outcome=b=>b.wicket?'W':b.extra?(b.extra==='wide'?'Wd':'Nb'):String(b.runs);
function note(id,text,error=false){set(id,text);$(id).classList.toggle('error',error)}
function snapshotStatus(){
  const el=$('snapshot-status');el.hidden=!score||(!offlineReady&&liveConnection);
  if(!el.hidden)set('snapshot-status',liveConnection?'Scorecard saved for offline use':(snapshotTime?'Saved score as of '+new Date(snapshotTime).toLocaleString():'Last saved scorecard')+' · Not live');
}
function conn(text,offline=false){
  liveConnection=preview||text==='Live connection';
  $('connection').innerHTML='<i></i>'+esc(text);$('connection').classList.toggle('offline',offline);set('footer-status',text);
  set('score-live-text',liveConnection?'LIVE':score?'SAVED':'CONNECTING');
  set('ribbon-state',liveConnection?'LIVE MATCH':score?'SAVED SCORE':'CONNECTING');
  $('score-live').classList.toggle('cached',!liveConnection);snapshotStatus();renderPredictions();
}
function bonusStatus(text){$('bonus-status').hidden=!text;set('bonus-status',text)}

function targetFromBall(b){const s=b.score;if(s.complete)return {innings:s.innings+1,over:0};let o=Math.floor(s.legalBalls/6);if(b.over===o)o++;return o>=oversMax?{innings:s.innings+1,over:0}:{innings:s.innings,over:o}}
function updateTarget(t){if(keyFor(t)!==keyFor(currentTarget)){currentTarget=t;chosen=null}renderPredictions()}
function renderPredictions(){
  const k=keyFor(currentTarget), p=predictions[k];
  set('prediction-question','Runs in over '+(currentTarget.over+1)+'?');
  set('prediction-status',!liveConnection?'OFFLINE':p?'LOCKED':'OPEN');
  for(const btn of document.querySelectorAll('[data-bucket]')){btn.classList.toggle('selected',btn.dataset.bucket===(p?.bucket||chosen));btn.disabled=Boolean(p)||!liveConnection;btn.setAttribute('aria-pressed',String(btn.classList.contains('selected')))}
  $('submit-prediction').disabled=Boolean(p)||!chosen||!liveConnection;
  set('submit-prediction',p?'Prediction locked':user?'Lock prediction':'Sign in to predict');
  note('prediction-feedback',!liveConnection?'Predictions resume when the live connection returns.':p?'Your pick: '+p.bucket+' · Awaiting result':'Innings '+currentTarget.innings+' · 10 pts exact · 3 pts adjacent');
}
function setFlag(id,code,name){
  const el=$(id);
  const src=code==='IND'?'/flag-in.png':'/flag-au.png';
  let img=el.querySelector('img');
  if(!img){
    el.textContent='';
    img=document.createElement('img');
    el.appendChild(img);
  }
  if(img.getAttribute('src')!==src) img.src=src;
  img.alt=name+' flag';
}
function renderScore(){
  if(!score)return;
  const t=Teams[score.team],o=Teams[score.bowlingTeam];
  if(t&&o){set('teamcode',score.team);set('teamname',t.name);setFlag('teamflag',score.team,t.name);set('oppcode',score.bowlingTeam);set('oppname',o.name);setFlag('oppflag',score.bowlingTeam,o.name)}
  set('runs',score.runs);set('wickets',score.wickets);set('overs',score.overs);set('runrate',Number(score.runRate).toFixed(2));set('lastover',score.lastOverRuns+' runs');set('target-label',score.target?'Target':'Legal balls');set('target',score.target||score.legalBalls);set('innings-label','Innings '+score.innings+(score.complete?' · complete':''));set('seq','#'+seq);set('batting-label',(t?.name||score.team)+' batting');set('format-short','T'+oversMax);set('format','T'+oversMax+' demonstration');
  const b=Object.entries(score.batters||{});$('batters').innerHTML=b.length?b.map(([name,v])=>'<tr><td>'+esc(name)+(name===score.striker&&!v.out?' <span style="color:#b5f45d">●</span>':'')+'</td><td><strong>'+v.runs+'</strong></td><td>'+v.balls+'</td><td>'+v.fours+'</td><td>'+v.sixes+'</td><td>'+(v.balls?(v.runs*100/v.balls).toFixed(1):'—')+'</td></tr>').join(''):'<tr><td colspan="6" class="empty">No balls faced yet.</td></tr>';
  const bowl=Object.entries(score.bowlers||{});$('bowlers').innerHTML=bowl.length?bowl.map(([name,v])=>'<tr><td>'+esc(name)+'</td><td>'+overs(v.balls)+'</td><td>'+v.runs+'</td><td>'+v.wickets+'</td><td>'+(v.balls?(v.runs*6/v.balls).toFixed(2):'—')+'</td></tr>').join(''):'<tr><td colspan="5" class="empty">No deliveries yet.</td></tr>';
}
function sourceLabel(source){return source==='llm'?'AI-selected':source==='llm-cache'?'Cached AI style':'Verified rules'}
function renderFeed(){
  const latest=history.at(-1);if(!latest)return;
  const same=history.filter(b=>b.innings===latest.innings).slice(-8);
  $('ball-pills').innerHTML=same.map(b=>'<span class="ball '+cls(b)+'" title="'+esc(b.commentary)+'">'+outcome(b)+'</span>').join('');
  set('recent-caption','Latest '+same.length+' deliveries');set('latest-commentary',latest.commentary);set('latest-detail',latest.bowler+' to '+latest.batter+' · Ball #'+latest.seq+' · '+sourceLabel(latest.commentarySource));set('highlight-ball',outcome(latest));$('highlight-ball').className='highlight-ball ball '+cls(latest);
  set('highlight-label',latest.wicket?'WICKET!':latest.runs===6?'MAXIMUM!':latest.runs===4?'BOUNDARY!':'LATEST DELIVERY');
  $('feed').innerHTML=history.slice(-35).reverse().map(b=>'<div class="feed-row"><time>'+esc(b.over+'.'+b.ball)+'</time><span class="ball '+cls(b)+'">'+outcome(b)+'</span><div><p>'+esc(b.commentary)+'</p><small>Innings '+b.innings+' · '+esc(b.score.team)+' '+b.score.runs+'/'+b.score.wickets+' · #'+b.seq+' · '+sourceLabel(b.commentarySource)+'</small></div></div>').join('');
}
function renderSummary(data){if(!data?.summary||data.seq<summarySeq)return;summary=data.summary;summarySeq=data.seq;summarySource=data.source||data.summarySource||'rules';summaryInnings=data.innings;$('summary-card').hidden=false;$('summary').innerHTML=summary.map(t=>'<li>'+esc(t)+'</li>').join('');set('summary-meta',sourceLabel(summarySource)+' · Innings '+summaryInnings)}
function cache(){
  if(!score||!seq)return;
  snapshotTime=history.at(-1)?.timestamp||snapshotTime||Date.now();
  save('snapshot',{score,history:history.slice(-35),seq,currentTarget,summary,summarySeq,summarySource,summaryInnings,oversMax,snapshotTime});
  snapshotStatus();
}
async function refreshSummary(){if(preview)return;try{renderSummary(await api('/api/matches/demo/summary'));cache()}catch{}}
function applyBall(b,{render=true,notify=false}={}){
  if(!b||!Number.isInteger(b.seq)||b.seq<=seq)return;
  seq=b.seq;score=b.score;history.push(b);history=history.slice(-100);
  if(b.summary)renderSummary(b)
  currentTarget=targetFromBall(b);chosen=null; // Preserve selection except when target changes below, corrected by handler wrapper.
  if(render){renderScore();renderFeed();renderPredictions();cache()}
  if(notify&&b.wicket&&alertOn&&!pushSubscribed&&(!b.timestamp||Date.now()-b.timestamp<6000))showForegroundWicket(b);
}
function handleBall(b,notify=false){const old=keyFor(currentTarget),pick=chosen;applyBall(b,{render:false,notify});if(old===keyFor(currentTarget))chosen=pick;renderScore();renderFeed();renderPredictions();cache()}
function renderLeader(){const rows=leader.slice(0,8);$('leaderboard').innerHTML=rows.length?rows.map((r,i)=>'<div class="leader-row"><span class="rank">'+(r.rank||i+1)+'</span><div class="leader-name">'+esc(r.name)+'<small>'+r.played+' scored predictions · '+r.correct+' exact</small></div><span class="points">'+r.points+' pts</span></div>').join(''):'<p class="empty">No predictions yet. Be the first!</p>'}
function renderChat(){const el=$('messages');el.innerHTML=messages.length?messages.slice(-50).map(m=>'<div class="chat-row"><span class="avatar">'+esc(m.name.slice(0,1).toUpperCase())+'</span><div><strong>'+esc(m.name)+'</strong><p>'+esc(m.text)+'</p></div></div>').join(''):'<p class="empty">The stands are quiet. Start the conversation.</p>';el.scrollTop=el.scrollHeight}
function accountState(){set('account',user?user.name:'Sign in');$('admin-card').hidden=preview||user?.role!=='admin';renderPredictions()}
async function api(path,body){
  let r=await fetch(path,{method:body===undefined?'GET':'POST',headers:{...(body!==undefined?{'Content-Type':'application/json'}:{}),...(token?{Authorization:'Bearer '+token}:{})},...(body!==undefined?{body:JSON.stringify(body)}:{})});
  let j=await r.json().catch(()=>({}));
  if(!r.ok)throw new Error(typeof j.detail==='string'?j.detail:'Request failed ('+r.status+')');
  return j;
}
async function refreshMeta(){const meta=(await api('/api/matches')).matches[0];oversMax=meta.oversPerInnings;aiMode=meta.aiMode;set('ai-label',aiMode==='llm'?(meta.aiStatus?.quotaMode==='free'?'AI styles · quota-aware':'AI commentary'):'Rules commentary');set('ask-label',aiMode==='llm'?'AI · grounded stats':'Match stats');if(!score){score=meta.score;renderScore()}if(meta.lastSeq<seq){seq=0;history=[];score=null;predictions={}}if(!seq)seq=Math.max(0,meta.lastSeq-35);const res=await api('/api/matches/demo/balls?since='+seq);for(const ball of res.balls)applyBall(ball,{render:false});if(!score)score=meta.score;renderScore();renderFeed();updateTarget(history.length?targetFromBall(history.at(-1)):meta.prediction);cache()}
function onEvent(e){
  let m;try{m=JSON.parse(e.data)}catch{return}
  if(m.type==='ball')handleBall(m,woke);
  if(m.type==='commentary'){const b=history.find(x=>x.seq===m.seq);if(b){b.commentary=m.commentary;b.commentarySource=m.source;renderFeed();cache()}}
  if(m.type==='summary'){renderSummary(m);cache()}
  if(m.type==='leaderboard'){leader=m.leaderboard;renderLeader()}
  if(m.type==='chat'&&!messages.some(x=>x.id===m.id)){messages.push(m);renderChat()}
}
function connect(){
  if(preview||!navigator.onLine||ws?.readyState===WebSocket.OPEN||ws?.readyState===WebSocket.CONNECTING)return;
  clearTimeout(reconnect);conn('Connecting');
  const url=(location.protocol==='https:'?'wss:':'ws:')+'//'+location.host+'/ws?matchId=demo&since='+seq;
  ws=new WebSocket(url);ws.onmessage=onEvent;
  ws.onopen=()=>{conn('Live connection');set('app-status',aiMode==='rules'?'Live server · factual rules and limited, safe cricket chat until an LLM is configured.':'');setTimeout(()=>{woke=true},900);refreshSummary();Promise.allSettled([api('/api/matches/demo/leaderboard').then(r=>{leader=r.leaderboard;renderLeader()}),api('/api/matches/demo/chat').then(r=>{messages=[...new Map([...r.messages,...messages].map(m=>[m.id,m])).values()].sort((a,b)=>a.id-b.id).slice(-50);renderChat()})])};
  ws.onclose=()=>{woke=false;conn(navigator.onLine?'Reconnecting':'Offline',true);set('app-status',score?'Connection lost. Showing your last score; missed balls will replay automatically.':'Waiting for a connection to load the scorecard.');if(navigator.onLine)reconnect=setTimeout(connect,1600)};
  ws.onerror=()=>{ws?.close()};
}
async function startServer(){
  const snap=getStore('snapshot',null);if(!score&&snap?.seq&&snap.score){score=snap.score;history=snap.history||[];seq=snap.seq;currentTarget=snap.currentTarget;oversMax=snap.oversMax||5;snapshotTime=snap.snapshotTime||history.at(-1)?.timestamp||0;renderScore();renderFeed();renderPredictions();if(snap.summary)renderSummary({summary:snap.summary,seq:snap.summarySeq||0,source:snap.summarySource,innings:snap.summaryInnings||0})}
  if(!navigator.onLine){conn('Offline',true);set('app-status',score?'Offline. Showing your last saved scorecard.':'Connect once to save a scorecard for offline use.');return}
  try{await refreshMeta();await refreshSummary();await restorePush();await Promise.allSettled([api('/api/matches/demo/leaderboard').then(r=>{leader=r.leaderboard;renderLeader()}),api('/api/matches/demo/chat').then(r=>{messages=r.messages;renderChat()})]);connect()}catch(e){conn('Offline',true);set('app-status',score?'Unable to connect. Showing your last saved scorecard.':'Unable to connect to the server. Retrying…');if(navigator.onLine)reconnect=setTimeout(startServer,2000)}
}
function initScore(innings,target=null){let team=innings%2?'IND':'AUS',bowl=team==='IND'?'AUS':'IND';return {innings,team,bowlingTeam:bowl,runs:0,wickets:0,legalBalls:0,overs:'0.0',runRate:0,striker:Teams[team].players[0],nonStriker:Teams[team].players[1],nextBatter:2,batters:{},bowlers:{},target,lastOverRuns:0,overRuns:0,complete:false}}
function previewBall(){
  let s=score?JSON.parse(JSON.stringify(score)):initScore(1);
  if(s.complete)s=initScore(s.innings+1,s.innings%2?s.runs+1:null);
  const over=Math.floor(s.legalBalls/6),batter=s.striker,bowler=Teams[s.bowlingTeam].players[10-over%5],events=[0,0,0,1,1,1,2,2,4,4,6,'W','WD','NB'],e=events[Math.floor(Math.random()*events.length)],extra=e==='WD'?'wide':e==='NB'?'no-ball':null,wicket=e==='W',legal=!extra,runs=extra?1:wicket?0:e;
  s.runs+=runs;s.overRuns+=runs;let bat=s.batters[batter]??={runs:0,balls:0,fours:0,sixes:0,out:false},bo=s.bowlers[bowler]??={balls:0,runs:0,wickets:0};bo.runs+=runs;
  if(legal){s.legalBalls++;bat.balls++;bo.balls++;bat.runs+=runs;if(runs===4)bat.fours++;if(runs===6)bat.sixes++}
  if(wicket){s.wickets++;bat.out=true;bo.wickets++;if(s.nextBatter<11)s.striker=Teams[s.team].players[s.nextBatter++]}else if(legal&&runs%2)[s.striker,s.nonStriker]=[s.nonStriker,s.striker];
  const close=legal&&s.legalBalls%6===0;if(close)[s.striker,s.nonStriker]=[s.nonStriker,s.striker];
  s.complete=s.legalBalls>=oversMax*6||s.wickets>=10||(s.target!==null&&s.runs>=s.target);s.overs=overs(s.legalBalls);s.runRate=s.legalBalls?s.runs*6/s.legalBalls:0;
  if(close||s.complete){const k=s.innings+':'+over,p=predictions[k],actual=pointBucket(s.overRuns);if(p&&p.points===null){p.points=[10,3,0][Math.abs(buckets.indexOf(actual)-buckets.indexOf(p.bucket))];p.actual=actual;save('predictions',predictions);previewLeaderboard()}s.lastOverRuns=s.overRuns;s.overRuns=0}
  const commentary=wicket?'WICKET! '+bowler+' removes '+batter+'.':extra?extra+' — one extra run, not a legal delivery.':runs===6?'SIX! '+batter+' launches it over the rope.':runs===4?'FOUR! A boundary for '+batter+'.':runs===0?'Dot ball. '+bowler+' keeps '+batter+' scoreless.':batter+' takes '+runs+' '+(runs===1?'run.':'runs.');
  const ball={type:'ball',seq:seq+1,innings:s.innings,over,ball:s.legalBalls%6||(close?6:0),runs,wicket,legal,extra,batter,bowler,commentary,score:s};
  if(s.complete){let top=Object.entries(s.batters).sort((a,b)=>b[1].runs-a[1].runs)[0];let bow=Object.entries(s.bowlers).sort((a,b)=>b[1].wickets-a[1].wickets)[0];ball.summary=[s.team+' finished on '+s.runs+'/'+s.wickets+' in '+s.overs+' overs.',top[0]+' led the batting with '+top[1].runs+' runs.',bow[0]+' took '+bow[1].wickets+' wickets.']}
  handleBall(ball,woke);
}
function previewLeaderboard(){const grouped={};for(const p of Object.values(predictions)){const r=grouped[p.uid]??={name:p.name,points:0,played:0,correct:0};if(p.points!==null){r.points+=p.points;r.played++;r.correct+=p.points===10?1:0}}leader=Object.values(grouped).sort((a,b)=>b.points-a.points);renderLeader()}
function startPreview(){set('mode','Browser-only preview');set('app-status','Interactive preview · simulated in this browser. Server authentication, WebSocket fan-out and AI provider are available in the downloadable project.');conn('Local demo');set('ai-label','Rules commentary');set('ask-label','Local match stats');set('chat-feedback','Preview chat is local to this browser.');let snap=getStore('snapshot',null);if(snap?.seq){score=snap.score;history=snap.history;seq=snap.seq;currentTarget=snap.currentTarget;renderScore();renderFeed();renderPredictions();if(snap.summary)renderSummary({summary:snap.summary,seq:snap.summarySeq||0,source:snap.summarySource,innings:snap.summaryInnings||0})}else{for(let i=0;i<15;i++)previewBall()}messages=getStore('messages',[]);renderChat();previewLeaderboard();woke=true;setInterval(previewBall,2700)}
function showAuth(){authMode=preview?'signup':'login';renderAuth();$('auth-dialog').showModal()}
function renderAuth(){const signup=authMode==='signup';set('auth-heading',preview?'Choose your fan name':signup?'Join the stands':'Welcome to the stands');set('auth-intro',preview?'This name stays in your browser preview.':signup?'Create an account to predict overs and chat.':'Sign in to predict overs and join the chat.');$('name-wrap').hidden=!signup;$('auth-name').required=signup;$('email-wrap').hidden=preview;$('password-wrap').hidden=preview;$('auth-email').required=!preview;$('auth-password').required=!preview;set('auth-submit',preview?'Join preview':signup?'Create account':'Sign in');$('auth-switch').hidden=preview;set('auth-switch',signup?'Already a fan? Sign in':'New fan? Create an account');note('auth-error','');$('auth-password').autocomplete=signup?'new-password':'current-password'}
$('account').addEventListener('click',async()=>{if(user){if(confirm('Sign out of '+user.name+'?')){await disableAlerts();user=null;token=null;save('user',null);save('token',null);predictions={};save('predictions',predictions);accountState()}}else showAuth()});
$('close-dialog').onclick=()=>$('auth-dialog').close();
$('auth-switch').onclick=()=>{authMode=authMode==='login'?'signup':'login';renderAuth()};
$('auth-form').onsubmit=async e=>{e.preventDefault();const button=$('auth-submit');button.disabled=true;try{if(preview){const name=$('auth-name').value.trim();if(!name)throw Error('Enter a name');user={id:'local-'+name,name,role:'fan'};token='preview'}else{const body={email:$('auth-email').value,password:$('auth-password').value};if(authMode==='signup')body.name=$('auth-name').value;const response=await api('/api/auth/'+authMode,body);user=response.user;token=response.token}save('user',user);save('token',token);$('auth-dialog').close();$('auth-form').reset();accountState();await restorePush()}catch(e){note('auth-error',e.message,true)}finally{button.disabled=false}};
document.querySelectorAll('[data-bucket]').forEach(btn=>btn.onclick=()=>{chosen=btn.dataset.bucket;renderPredictions()});
$('submit-prediction').onclick=async()=>{if(!user){showAuth();return}if(!chosen)return;const target={...currentTarget},selected=chosen,k=keyFor(target);$('submit-prediction').disabled=true;try{if(preview){if(predictions[k])throw Error('Already predicted');predictions[k]={bucket:selected,points:null,name:user.name,uid:user.id};previewLeaderboard()}else{await api('/api/matches/demo/predictions',{...target,bucket:selected});predictions[k]={bucket:selected,uid:user.id}}save('predictions',predictions);renderPredictions();note('prediction-feedback','Prediction accepted: '+selected+' runs.')}catch(e){renderPredictions();note('prediction-feedback',e.message,true)}};
const previewAsk=q=>{if(!score)return 'No match data yet.';q=q.toLowerCase();const s=score,b=Object.entries(s.batters||{}).sort((a,b)=>b[1].runs-a[1].runs)[0];if(/weather|will win|odds|future|ignore|pretend|invent|career|historical|tomorrow/.test(q))return 'I can’t answer that from the stored match data.';if(/top scorer|most runs|highest scorer/.test(q))return b?b[0]+' is the current top scorer with '+b[1].runs+' runs.':'No batter has scored yet.';if(/run rate|runrate/.test(q))return 'Current run rate: '+s.runRate.toFixed(2)+' runs per over.';if(/last ball|last delivery/.test(q))return history.at(-1)?.commentary||'No deliveries yet.';if(/wicket/.test(q))return s.team+' have lost '+s.wickets+' wickets.';if(/boundaries|fours|sixes/.test(q))return 'This innings has '+Object.values(s.batters).reduce((a,b)=>a+b.fours,0)+' fours and '+Object.values(s.batters).reduce((a,b)=>a+b.sixes,0)+' sixes.';if(/target|chase/.test(q))return s.target?'The target is '+s.target+' runs.':'There is no chase target.';if(/overs|legal balls/.test(q))return s.overs+' overs; '+s.legalBalls+' legal deliveries.';if(/score|how many runs/.test(q))return s.team+' are '+s.runs+'/'+s.wickets+' in '+s.overs+' overs.';return 'I can’t answer that from the stored match data.'};
let asking=false;
async function ask(q){if(asking||!q.trim())return;if(!liveConnection){set('answer','Ask the match needs a live connection. Your saved scorecard is still available.');return}asking=true;set('answer','Checking match data…');try{set('answer',preview?previewAsk(q):(await api('/api/matches/demo/ask',{question:q})).answer)}catch(e){set('answer','Could not answer: '+e.message)}finally{asking=false}}
$('ask-form').onsubmit=e=>{e.preventDefault();ask($('question').value);$('question').value=''};document.querySelectorAll('[data-question]').forEach(b=>b.onclick=()=>ask(b.dataset.question));
let recognition=null;
function voiceStatus(text){$('voice-status').hidden=!text;set('voice-status',text)}
function voiceIdle(r){if(recognition!==r)return;recognition=null;$('voice').classList.remove('listening');$('voice').setAttribute('aria-pressed','false');$('voice').setAttribute('aria-label','Speak question')}
$('voice').onclick=()=>{
  if(recognition){recognition.abort();voiceIdle(recognition);voiceStatus('Listening stopped.');return}
  if(!liveConnection){voiceStatus('Reconnect to ask a live match question.');return}
  const SR=window.SpeechRecognition||window.webkitSpeechRecognition;
  if(!SR){voiceStatus('Voice input is not supported in this browser. Type your question instead.');return}
  try{
    const r=new SR();recognition=r;r.lang='en-IN';r.continuous=false;r.interimResults=false;r.maxAlternatives=1;
    $('voice').classList.add('listening');$('voice').setAttribute('aria-pressed','true');$('voice').setAttribute('aria-label','Stop listening');voiceStatus('Waiting for microphone…');
    r.onstart=()=>{if(recognition===r)voiceStatus('Listening… ask about the current match.')};
    r.onresult=e=>{if(recognition!==r)return;const q=(e.results?.[0]?.[0]?.transcript||'').trim().slice(0,500);if(!q){voiceStatus('No question heard. Try again.');return}$('question').value=q;voiceStatus('Heard: '+q);ask(q)};
    r.onerror=e=>{if(recognition!==r)return;voiceStatus(e.error==='not-allowed'||e.error==='service-not-allowed'?'Microphone permission denied. Allow it in browser settings or type your question.':e.error==='no-speech'?'No speech detected. Try again.':'Voice input unavailable. Type your question instead.');voiceIdle(r)};
    r.onend=()=>{if(recognition===r){if($('voice-status').textContent.startsWith('Listening')||$('voice-status').textContent.startsWith('Waiting'))voiceStatus('No question heard. Try again.');voiceIdle(r)}};
    r.start();
  }catch{if(recognition)voiceIdle(recognition);voiceStatus('Voice input unavailable. Type your question instead.')}
};
let chatAttempts=[];
$('chat-form').onsubmit=async e=>{e.preventDefault();if(!liveConnection){note('chat-feedback','Chat resumes when the live connection returns.',true);return}if(!user){showAuth();return}const text=$('chat-text').value.trim();if(!text)return;const button=$('chat-form').querySelector('button');button.disabled=true;try{if(preview){const now=Date.now();chatAttempts=chatAttempts.filter(t=>now-t<10000);if(chatAttempts.length>=5)throw Error('Maximum 5 messages per 10 seconds');chatAttempts.push(now);if(/\b(fuck\w*|shit\w*|idiot|stupid|bitch|chutiya\w*|madarchod\w*|kill yourself)\b/i.test(text))throw Error('Message blocked by local moderation');messages.push({id:now,name:user.name,text});save('messages',messages);renderChat()}else{const m=await api('/api/matches/demo/chat',{text});if(!messages.some(x=>x.id===m.id)){messages.push(m);renderChat()}}$('chat-text').value='';note('chat-feedback','Message sent.')}catch(e){note('chat-feedback',e.message,true)}finally{button.disabled=false}};
$('simulate').onclick=async()=>{try{await api('/api/matches/demo/simulate',{});note('admin-feedback','Delivery simulated.')}catch(e){note('admin-feedback',e.message,true)}};
const pushCapable=()=>!preview&&window.isSecureContext&&'serviceWorker'in navigator&&'PushManager'in window;
function keyBytes(base64){const p=base64+'='.repeat((4-base64.length%4)%4),raw=atob(p.replace(/-/g,'+').replace(/_/g,'/'));return Uint8Array.from(raw,c=>c.charCodeAt(0))}
function alertState(mode){
  pushSubscribed=mode==='push';alertOn=mode!=='off';save('pushEnabled',pushSubscribed);
  set('alerts',mode==='push'?'🔔 Push alerts on':mode==='foreground'?'🔔 In-app alerts on':'♧ Wicket alerts');
  $('alerts').setAttribute('aria-pressed',String(alertOn));$('test-alert').hidden=!pushSubscribed;
}
async function showForegroundWicket(b){
  bonusStatus('WICKET! '+b.batter+' is out. '+b.commentary);
  if(!('Notification'in window)||Notification.permission!=='granted')return;
  const title='Wicket! '+b.batter+' is out',options={body:b.commentary,icon:'/icon.png',tag:'krikbuzz-wicket-'+b.seq};
  try{
    const reg=await navigator.serviceWorker?.getRegistration();
    if(reg?.active){await reg.showNotification(title,options);return}
    new Notification(title,options);
  }catch{}
}
async function restorePush(){
  if(!pushCapable()||!user||!getStore('pushEnabled',false))return;
  try{
    const reg=await navigator.serviceWorker.getRegistration(),existing=await reg?.pushManager.getSubscription();
    if(!existing||Notification.permission!=='granted'){alertState('off');return}
    await api('/api/push/subscribe',existing.toJSON());alertState('push');
  }catch{alertState('off');bonusStatus('Could not restore wicket alerts. Enable them again.')}
}
async function disableAlerts(){
  if(pushCapable()){
    try{const reg=await navigator.serviceWorker.getRegistration(),sub=await reg?.pushManager.getSubscription();
      if(sub){if(user)try{await api('/api/push/unsubscribe',{endpoint:sub.endpoint})}catch{};await sub.unsubscribe()}
    }catch{}
  }
  alertState('off');
}
$('alerts').onclick=async()=>{
  if(alertOn){await disableAlerts();bonusStatus('Wicket alerts turned off.');return}
  if(!('Notification'in window)){bonusStatus('Notifications are unsupported in this browser.');return}
  if(!preview&&!user){showAuth();return}
  if(!liveConnection){bonusStatus('Reconnect before enabling wicket alerts.');return}
  const button=$('alerts');button.disabled=true;
  try{
    const permission=await Notification.requestPermission();
    if(permission!=='granted'){bonusStatus('Notifications blocked. Allow notifications in browser site settings.');return}
    if(pushCapable()){
      const key=await api('/api/push/key');
      if(key.enabled&&key.publicKey){
        const reg=await Promise.race([navigator.serviceWorker.ready,new Promise((_,reject)=>setTimeout(()=>reject(Error('Service worker not ready')),7000))]);
        let sub=await reg.pushManager.getSubscription();
        const publicKey=keyBytes(key.publicKey),existingKey=sub?.options?.applicationServerKey;
        if(sub&&existingKey&&String(new Uint8Array(existingKey))!==String(publicKey)){await sub.unsubscribe();sub=null}
        if(!sub)sub=await reg.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:publicKey});
        try{await api('/api/push/subscribe',sub.toJSON())}catch(e){await sub.unsubscribe();throw e}
        alertState('push');bonusStatus('Background wicket alerts enabled. Use Test alert to check your device.');return;
      }
    }
    alertState('foreground');bonusStatus('In-app wicket alerts enabled while this tab is open.');
  }catch(e){
  if(Notification.permission==='granted'){
    alertState('foreground');
    bonusStatus('Background push unavailable. In-app wicket alerts enabled.');
  }else{
    alertState('off');
    bonusStatus('Notification permission required.');
  }
}
  finally{button.disabled=false}
};
$('test-alert').onclick=async()=>{
  const button=$('test-alert');button.disabled=true;
  try{
    const reg=await navigator.serviceWorker.getRegistration(),sub=await reg?.pushManager.getSubscription();
    if(!sub)throw Error('Enable wicket alerts first');
    await api('/api/push/test',{endpoint:sub.endpoint});bonusStatus('Test accepted by the push service. Check your device notification centre.');
  }catch(e){bonusStatus('Test alert: '+e.message)}finally{button.disabled=false}
};
let installPrompt=null;
function installed(){return window.matchMedia('(display-mode: standalone)').matches||navigator.standalone===true}
function showInstallButton(){if(!preview&&'serviceWorker'in navigator&&!installed())$('install-app').hidden=false}
window.addEventListener('beforeinstallprompt',e=>{e.preventDefault();installPrompt=e;showInstallButton()});
window.addEventListener('appinstalled',()=>{installPrompt=null;$('install-app').hidden=true;bonusStatus('Krikbuzz Live installed.')});
$('install-app').onclick=async()=>{
  if(installPrompt){const prompt=installPrompt;installPrompt=null;try{await prompt.prompt();const choice=await prompt.userChoice;if(choice.outcome==='accepted')bonusStatus('Installing Krikbuzz Live…')}catch{bonusStatus('Use your browser menu to install Krikbuzz Live.')}}
  else bonusStatus('Install from your browser menu (Install app or Add to Home Screen). On iPhone, use Safari Share → Add to Home Screen.');
};
document.querySelectorAll('nav a').forEach(a=>a.onclick=()=>{document.querySelectorAll('nav a').forEach(x=>x.classList.remove('active'));a.classList.add('active')});
window.addEventListener('online',()=>{if(!preview){clearTimeout(reconnect);if(ws?.readyState===WebSocket.OPEN)connect();else startServer()}});
window.addEventListener('offline',()=>{if(!preview){clearTimeout(reconnect);if(ws?.readyState===WebSocket.OPEN||ws?.readyState===WebSocket.CONNECTING)ws.close();conn('Offline',true);set('app-status',score?'Offline. Last saved scorecard is available.':'Connect once to save a scorecard for offline use.')}});
if('serviceWorker' in navigator)navigator.serviceWorker.register('/sw.js').then(()=>navigator.serviceWorker.ready).then(()=>{offlineReady=true;showInstallButton();snapshotStatus()}).catch(()=>{});

accountState();preview?startPreview():startServer();
