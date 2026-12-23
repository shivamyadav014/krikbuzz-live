const CACHE='krikbuzz-v5';
const ASSETS=['/','/style.css','/app.js','/config.js','/manifest.webmanifest','/icon.png','/icon512.png','/flag-in.png','/flag-au.png'];
self.addEventListener('install',e=>{
  e.waitUntil((async()=>{const cache=await caches.open(CACHE);await cache.addAll(ASSETS);await self.skipWaiting()})());
});
self.addEventListener('activate',e=>{
  e.waitUntil((async()=>{const keys=await caches.keys();await Promise.all(keys.filter(k=>k.startsWith('krikbuzz-')&&k!==CACHE).map(k=>caches.delete(k)));await self.clients.claim()})());
});
self.addEventListener('fetch',e=>{
  const url=new URL(e.request.url),navigation=e.request.mode==='navigate';
  // Never cache authenticated API responses, writes or WebSocket traffic.
  if(e.request.method!=='GET'||url.origin!==self.location.origin||url.pathname.startsWith('/api/')||url.pathname==='/ws')return;
  if(!navigation&&!ASSETS.includes(url.pathname))return;
  e.respondWith((async()=>{
    const cache=await caches.open(CACHE);
    const path=navigation?'/':url.pathname;
    // Keep shell and scripts from the same version. A new service-worker version
    // atomically precaches the updated shell. API and match data remain live.
    const saved=await cache.match(path);
    if(saved)return saved;
    try{
      const response=await fetch(e.request);
      if(response.ok)await cache.put(path,response.clone());
      return response;
    }catch{return Response.error()}
  })());
});
// A push event is handled even when the match tab is closed.
self.addEventListener('push',e=>{
  let p;
  try{p=e.data.json()}catch{p={title:'Krikbuzz Live',body:'Match update'}}
  if(!p||typeof p!=='object')p={};
  const tag=p.tag==='krikbuzz-test'?'krikbuzz-test':'krikbuzz-wicket-'+String(p.seq||Date.now());
  e.waitUntil(self.registration.showNotification(String(p.title||'Krikbuzz Live'),{
    body:String(p.body||''),icon:'/icon.png',badge:'/icon.png',tag,data:{url:'/#match'}
  }));
});
self.addEventListener('notificationclick',e=>{
  e.notification.close();
  e.waitUntil((async()=>{
    const windows=await self.clients.matchAll({type:'window',includeUncontrolled:true});
    for(const client of windows){if(new URL(client.url).origin===self.location.origin){await client.focus();return}}
    await self.clients.openWindow('/#match');
  })());
});
