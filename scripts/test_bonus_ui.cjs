// Deterministic browser API mocks: exercise the actual client and service worker
// scripts without claiming real microphone or external push delivery.
const assert=require('node:assert/strict');
const {readFileSync}=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const root=path.resolve(__dirname,'..','frontend');
const source=name=>readFileSync(path.join(root,name),'utf8');

async function serviceWorker(){
  const handlers={},stored=new Map(),removed=[],shown=[];
  let focused=false,opened='';
  const cache={async addAll(paths){for(const p of paths)stored.set(p,{path:p,ok:true})},async match(p){return stored.get(p)},async put(p,r){stored.set(p,r)}};
  const context={URL,Response,Date,caches:{async open(){return cache},async keys(){return ['krikbuzz-v3','krikbuzz-v5','other-app']},async delete(k){removed.push(k)}},
    fetch:async()=>{throw Error('offline')},
    self:{location:{origin:'https://demo.example'},addEventListener:(name,fn)=>handlers[name]=fn,skipWaiting:async()=>{},registration:{async showNotification(title,options){shown.push({title,options})}},clients:{async claim(){},async matchAll(){return [{url:'https://demo.example/',async focus(){focused=true}}]},async openWindow(url){opened=url}}}};
  vm.runInNewContext(source('sw.js'),context);
  const call=async(name,event={})=>{let promise;handlers[name]({...event,waitUntil:p=>promise=p,respondWith:p=>promise=p});return await promise};
  await call('install');assert(stored.has('/')&&stored.has('/app.js')&&stored.has('/manifest.webmanifest')&&stored.has('/flag-in.png')&&stored.has('/flag-au.png'));
  await call('activate');assert.deepEqual(removed,['krikbuzz-v3']);
  const shell=await call('fetch',{request:{url:'https://demo.example/?offline=1',method:'GET',mode:'navigate'}});assert.equal(shell.path,'/');
  const script=await call('fetch',{request:{url:'https://demo.example/app.js',method:'GET',mode:'same-origin'}});assert.equal(script.path,'/app.js');
  assert.equal(await call('fetch',{request:{url:'https://demo.example/api/matches',method:'GET',mode:'cors'}}),undefined);
  assert.equal(await call('fetch',{request:{url:'https://demo.example/api/auth/login',method:'POST',mode:'cors'}}),undefined);
  await call('push',{data:{json:()=>({title:'Wicket!',body:'Batter out',seq:73})}});
  assert.equal(shown[0].options.tag,'krikbuzz-wicket-73');
  assert.equal(shown[0].title,'Wicket!');
  await call('push',{data:{json:()=>({title:'Test',tag:'krikbuzz-test'})}});
  assert.equal(shown[1].options.tag,'krikbuzz-test');
  await call('notificationclick',{notification:{close(){}}});assert(focused);assert.equal(opened,'');
  console.log('PASS: shell asset precache, offline navigation, API bypass, notification event and click');
}

async function app(){
  const elements=new Map(),listeners={},requests=[];
  function element(id){if(!elements.has(id)){const classes=new Set();elements.set(id,{id,textContent:'',innerHTML:'',value:'',hidden:false,disabled:false,dataset:{},attrs:{},classList:{add:x=>classes.add(x),remove:x=>classes.delete(x),toggle:(x,on)=>on?classes.add(x):classes.delete(x),contains:x=>classes.has(x)},setAttribute(k,v){this.attrs[k]=v},getAttribute(k){return this[k]||this.attrs[k]||null},addEventListener(){},querySelector(){return element(id+'-child')},showModal(){},close(){},reset(){}})}return elements.get(id)}
  // Simulate reopening the app offline with a genuine persisted scorecard.
  const score={team:'IND',bowlingTeam:'AUS',innings:1,runs:12,wickets:1,legalBalls:6,overs:'1.0',runRate:12,lastOverRuns:12,target:null,batters:{'Rohit Sharma':{runs:12,balls:6,fours:3,sixes:0,out:false}},bowlers:{'Mitchell Starc':{balls:6,runs:12,wickets:1}},striker:'Rohit Sharma'};
  const ball={seq:7,innings:1,over:0,ball:6,runs:4,legal:true,wicket:false,score,batter:'Rohit Sharma',bowler:'Mitchell Starc',commentary:'Four runs.',timestamp:1700000000000};
  const snapshot={score,history:[ball],seq:7,currentTarget:{innings:1,over:1},snapshotTime:ball.timestamp};
  const data=new Map([['krikbuzz-server:snapshot',JSON.stringify(snapshot)]]);
  let recognition;
  class SpeechRecognition{constructor(){recognition=this}start(){this.onstart?.()}abort(){this.onend?.()}}
  const context={console,Date,JSON,Map,Uint8Array,Promise,Error,Number,Math,String,Boolean,Object,Array,RegExp,setTimeout:()=>0,clearTimeout(){},setInterval(){},confirm:()=>false,atob,
    localStorage:{getItem:k=>data.get(k)||null,setItem:(k,v)=>data.set(k,v)},
    WebSocket:{OPEN:1,CONNECTING:0},navigator:{onLine:false},location:{protocol:'https:',host:'demo.example'},
    window:{KRIKBUZZ_PREVIEW:false,isSecureContext:true,SpeechRecognition,addEventListener:(name,fn)=>listeners[name]=fn,matchMedia:()=>({matches:false})},
    document:{getElementById:element,querySelectorAll:()=>[]},
    fetch:async(url,options)=>{requests.push({url,options});return {ok:true,json:async()=>({answer:'Verified top scorer: Rohit Sharma, 12 runs.'})}},
  };
  vm.createContext(context);vm.runInContext(source('app.js'),context);
  assert.equal(element('teamflag-child').src,'/flag-in.png');assert.equal(element('oppflag-child').src,'/flag-au.png');
  assert.equal(element('runs').textContent,12);assert.equal(element('wickets').textContent,1);
  assert.equal(element('score-live-text').textContent,'SAVED');
  assert.match(element('snapshot-status').textContent,/Not live/);
  assert.equal(element('submit-prediction').disabled,true);assert.equal(requests.length,0);
  element('voice').onclick();assert.match(element('voice-status').textContent,/Reconnect/);
  vm.runInContext("conn('Live connection')",context);
  element('voice').onclick();assert.match(element('voice-status').textContent,/Listening/);
  recognition.onresult({results:[[{transcript:'Who is the top scorer?'}]]});recognition.onend();
  await new Promise(resolve=>setImmediate(resolve));
  assert.equal(element('question').value,'Who is the top scorer?');
  assert.equal(requests.at(-1).url,'/api/matches/demo/ask');
  assert.equal(JSON.parse(requests.at(-1).options.body).question,'Who is the top scorer?');
  assert.match(element('answer').textContent,/12 runs/);assert.equal(element('voice').attrs['aria-pressed'],'false');
  element('voice').onclick();recognition.onerror({error:'not-allowed'});assert.match(element('voice-status').textContent,/permission denied/);
  context.navigator.serviceWorker={};let prompted=false;
  listeners.beforeinstallprompt({preventDefault(){},async prompt(){prompted=true},userChoice:Promise.resolve({outcome:'accepted'})});
  assert.equal(element('install-app').hidden,false);await element('install-app').onclick();assert(prompted);
  context.navigator.onLine=false;listeners.offline();assert.equal(element('score-live-text').textContent,'SAVED');
  console.log('PASS: offline scorecard rehydration, honest stale status, voice-to-Ask API and microphone denial');
}
(async()=>{await serviceWorker();await app()})().catch(e=>{console.error(e);process.exitCode=1});
