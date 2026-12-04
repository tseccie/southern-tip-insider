const CACHE="sti-shell-v13";
const SHELL=["./","index.html","hero.jpg","share-qr.png","manifest.json","icon-192.png","icon-512.png","https://unpkg.com/leaflet@1.9.4/dist/leaflet.css","https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"];
self.addEventListener("install",e=>{e.waitUntil(caches.open(CACHE).then(c=>Promise.allSettled(SHELL.map(u=>c.add(u)))).then(()=>self.skipWaiting()))});
self.addEventListener("activate",e=>{e.waitUntil(caches.keys().then(k=>Promise.all(k.filter(n=>n.startsWith("sti-shell")&&n!==CACHE).map(n=>caches.delete(n)))).then(()=>self.clients.claim()))});
self.addEventListener("fetch",e=>{const r=e.request;if(r.method!=="GET")return;
 if(r.url.includes("open-meteo.com")||r.url.includes("listings.json"))return; // always live (app keeps its own offline copy)
 if(r.url.includes("tile.openstreetmap.org")){e.respondWith(caches.open("sti-tiles").then(c=>c.match(r).then(hit=>hit||fetch(r).then(res=>{c.put(r,res.clone());return res}).catch(()=>hit))));return}
 e.respondWith(fetch(r).then(res=>{if(res.ok&&(r.url.startsWith(self.location.origin)||r.url.includes("unpkg.com"))){const cp=res.clone();caches.open(CACHE).then(c=>c.put(r,cp))}return res}).catch(()=>caches.match(r).then(m=>m||caches.match("index.html"))))});
const ymd=d=>d.getFullYear()+String(d.getMonth()+1).padStart(2,"0")+String(d.getDate()).padStart(2,"0");
const pd=s=>{const[a,b,c]=s.split("-").map(Number);return new Date(a,b-1,c)};
async function notifyToday(){const c=await caches.open("sti-data");const r=await c.match("/__reminders");if(!r)return;
 const {lang,events}=await r.json();const sent=await c.match("/__sent").then(x=>x?x.json():{}).catch(()=>({}));
 const now=new Date(),today=new Date(now.getFullYear(),now.getMonth(),now.getDate()),tk=ymd(today);
 for(const e of events){if(today>=pd(e.start)&&today<=pd(e.end)&&!sent[e.k+tk]){
  await self.registration.showNotification((lang==="en"?"Today: ":"Vandag: ")+e.title,{body:e.when+" · "+e.town,icon:"icon-192.png",badge:"icon-192.png",tag:e.k+tk,data:{url:"./#gebeure"}});sent[e.k+tk]=1}}
 await c.put("/__sent",new Response(JSON.stringify(sent)))}
self.addEventListener("periodicsync",e=>{if(e.tag==="sti-daily")e.waitUntil(notifyToday())});
self.addEventListener("notificationclick",e=>{e.notification.close();e.waitUntil(self.clients.matchAll({type:"window"}).then(l=>{for(const c of l){if("focus"in c){c.navigate(e.notification.data.url);return c.focus()}}return self.clients.openWindow(e.notification.data.url)}))});
