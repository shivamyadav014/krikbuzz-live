const CACHE = 'krikbuzz-v2-flags';
const ASSETS = ['/', '/style.css', '/app.js', '/config.js', '/manifest.webmanifest','/icon.png','/icon512.png','/flag-in.png','/flag-au.png'];
self.addEventListener('install', e=>{e.waitUntil(caches.open(CACHE).then(c=>c.addAll(ASSETS)));self.skipWaiting()});
self.addEventListener('activate', e=>{e.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(k=>k!==CACHE).map(k=>caches.delete(k)))));self.clients.claim()});
self.addEventListener('fetch', e=>{
  const u=new URL(e.request.url);
  if(e.request.method!=='GET'||u.origin!==location.origin||u.pathname.startsWith('/api/')||u.pathname==='/ws')return;
  if(!ASSETS.includes(u.pathname)&&e.request.mode!=='navigate')return;
  e.respondWith(fetch(e.request).then(res=>{if(res.ok){const copy=res.clone();caches.open(CACHE).then(c=>c.put(e.request,copy))}return res}).catch(async()=>await caches.match(e.request)||(e.request.mode==='navigate'?await caches.match('/'):Response.error())));
});
// Browser Push service invokes this even when the match tab is closed.
self.addEventListener('push',e=>{
  let p;
  try{p=e.data.json()}catch{p={title:'Krikbuzz Live',body:'Match update',url:'/'}}
  e.waitUntil(self.registration.showNotification(String(p.title||'Wicket!'),{body:String(p.body||''),icon:'/icon.png',badge:'/icon.png',tag:'krikbuzz-wicket-'+String(p.seq||Date.now()),data:{url:'/#match'}}));
});
self.addEventListener('notificationclick',e=>{
  e.notification.close();
  e.waitUntil((async()=>{
    const windows=await clients.matchAll({type:'window',includeUncontrolled:true});
    for(const client of windows){if(new URL(client.url).origin===self.location.origin){await client.focus();return}}
    await clients.openWindow('/#match');
  })());
});
