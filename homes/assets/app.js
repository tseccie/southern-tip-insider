
(function(){
 var $=function(s,c){return (c||document).querySelector(s)},$$=function(s,c){return [].slice.call((c||document).querySelectorAll(s))};
 var lang='en';
 try{lang=localStorage.getItem('sti-lang')||((navigator.language||'').toLowerCase().indexOf('af')===0?'af':'en')}catch(e){}
 var onLang=[];
 function setLang(l){
  lang=l;try{localStorage.setItem('sti-lang',l)}catch(e){}
  document.documentElement.lang=l;
  $$('[data-en]').forEach(function(x){x.textContent=x.getAttribute('data-'+l)});
  $$('[data-wa-en]').forEach(function(a){a.href=a.getAttribute('data-wa-'+l)});
  $$('[data-ph-en]').forEach(function(i){i.placeholder=i.getAttribute('data-ph-'+l)});
  $$('.langbtn').forEach(function(b){b.textContent=l==='af'?'EN':'AF'});
  onLang.forEach(function(f){f()});
 }
 $$('.langbtn').forEach(function(b){b.addEventListener('click',function(){setLang(lang==='af'?'en':'af')})});

 /* ---------- overview: search + filters (kept in the page link so they can be shared) ---------- */
 var grid=$('#grid');
 if(grid){
  var cards=$$('.card',grid),shown=0,cnt=$('#count'),empty=$('#empty');
  var DEF={town:'all',type:'all',sort:'price-asc',q:'',beds:0,baths:0,min:0,max:0,f:[]};
  var state=JSON.parse(JSON.stringify(DEF));
  function label(){cnt.textContent=shown+(lang==='af'?(shown===1?' eiendom':' eiendomme'):(shown===1?' property':' properties'))}
  function pass(c){
   var d=c.dataset,p=+d.price||0;
   if(state.town!=='all'&&d.town!==state.town)return false;
   if(state.type!=='all'&&d.type!==state.type)return false;
   if(state.beds&&(+d.beds||0)<state.beds)return false;
   if(state.baths&&(+d.baths||0)<state.baths)return false;
   if((state.min||state.max)&&!p)return false;
   if(state.min&&p<state.min)return false;
   if(state.max&&p>state.max)return false;
   if(state.q&&d.search.indexOf(state.q)<0)return false;
   for(var i=0;i<state.f.length;i++){
    var f=state.f[i];
    if(f==='hideuo'){if(d.uo==='1')return false}
    else if((' '+d.flags+' ').indexOf(' '+f+' ')<0)return false;
   }
   return true;
  }
  function syncUrl(){
   var p=new URLSearchParams();
   ['town','type','q'].forEach(function(k){if(state[k]&&state[k]!==DEF[k])p.set(k,state[k])});
   ['beds','baths','min','max'].forEach(function(k){if(state[k])p.set(k,state[k])});
   if(state.sort!==DEF.sort)p.set('sort',state.sort);
   if(state.f.length)p.set('f',state.f.join(','));
   var qs=p.toString();
   try{history.replaceState(null,'',qs?('?'+qs):location.pathname)}catch(e){}
  }
  function apply(){
   shown=0;
   cards.forEach(function(c){var ok=pass(c);c.style.display=ok?'':'none';if(ok)shown++});
   cards.filter(function(c){return c.style.display!=='none'}).sort(function(a,b){
    if(state.sort==='price-asc')return (+a.dataset.price||9e12)-(+b.dataset.price||9e12);
    if(state.sort==='price-desc')return (+b.dataset.price||0)-(+a.dataset.price||0);
    return (b.dataset.date||'').localeCompare(a.dataset.date||'');
   }).forEach(function(c){grid.appendChild(c)});
   label();empty.style.display=shown?'none':'block';syncUrl();
  }
  onLang.push(label);
  function chipsFromState(){
   $$('.chips').forEach(function(box){
    var k=box.dataset.k,hit=false;
    $$('.chip',box).forEach(function(x){var on=x.dataset.v===state[k];x.classList.toggle('on',on);if(on)hit=true});
    if(!hit){state[k]='all';var a=$('.chip[data-v="all"]',box);if(a)a.classList.add('on')}
   });
   ['beds','baths','min','max','sort'].forEach(function(k){var s=$('#'+k);if(s)s.value=String(state[k])});
   if($('#q'))$('#q').value=state.q;
   $$('.tick input').forEach(function(i){i.checked=state.f.indexOf(i.dataset.f)>-1});
  }
  $$('.chips').forEach(function(box){
   box.addEventListener('click',function(e){
    var b=e.target.closest('.chip');if(!b)return;
    state[box.dataset.k]=b.dataset.v;chipsFromState();apply();
   });
  });
  ['beds','baths','min','max'].forEach(function(k){$('#'+k).addEventListener('change',function(e){state[k]=+e.target.value||0;apply()})});
  $('#sort').addEventListener('change',function(e){state.sort=e.target.value;apply()});
  $('#q').addEventListener('input',function(e){state.q=e.target.value.toLowerCase().trim();apply()});
  $$('.tick input').forEach(function(i){i.addEventListener('change',function(){
   state.f=$$('.tick input').filter(function(x){return x.checked}).map(function(x){return x.dataset.f});apply()})});
  $('#clear').addEventListener('click',function(){state=JSON.parse(JSON.stringify(DEF));chipsFromState();apply()});
  var shb=$('#sharef');
  if(shb)shb.addEventListener('click',function(){
   var d={title:document.title,url:location.href},o=shb.textContent;
   if(navigator.share){navigator.share(d).catch(function(){})}
   else if(navigator.clipboard){navigator.clipboard.writeText(d.url);shb.textContent=lang==='af'?'Skakel gekopieer ✓':'Link copied ✓';setTimeout(function(){shb.textContent=o},2000)}
  });
  var u=new URLSearchParams(location.search);
  if(u.get('town'))state.town=u.get('town');
  if(u.get('type'))state.type=u.get('type');
  if(u.get('q'))state.q=u.get('q').toLowerCase();
  ['beds','baths','min','max'].forEach(function(k){if(u.get(k))state[k]=+u.get(k)||0});
  if(u.get('sort'))state.sort=u.get('sort');
  if(u.get('f'))state.f=u.get('f').split(',').filter(Boolean);
  chipsFromState();apply();
 }

 /* ---------- gallery ---------- */
 var stage=$('#stage');
 if(stage){
  var thumbs=$$('.thumbs button'),i=0,main=$('#main'),ctr=$('#ctr'),lb=$('#lb'),lbi=$('#lbi'),lbc=$('#lbc');
  function show(n){
   i=(n+thumbs.length)%thumbs.length;
   var t=thumbs[i];main.src=t.dataset.full;main.alt=t.dataset.alt||'';
   thumbs.forEach(function(x){x.classList.remove('on')});t.classList.add('on');
   ctr.textContent=(i+1)+' / '+thumbs.length;
   if(t.scrollIntoView)t.scrollIntoView({block:'nearest',inline:'center',behavior:'smooth'});
   if(lb.classList.contains('on')){lbi.src=t.dataset.full;lbc.textContent=ctr.textContent}
  }
  thumbs.forEach(function(t,n){t.addEventListener('click',function(){show(n)})});
  $$('.nav.p').forEach(function(b){b.addEventListener('click',function(e){e.stopPropagation();show(i-1)})});
  $$('.nav.n').forEach(function(b){b.addEventListener('click',function(e){e.stopPropagation();show(i+1)})});
  function open(){lb.classList.add('on');lbi.src=thumbs[i].dataset.full;lbc.textContent=ctr.textContent}
  function close(){lb.classList.remove('on')}
  stage.addEventListener('click',open);$('#lbx').addEventListener('click',close);
  lb.addEventListener('click',function(e){if(e.target===lb)close()});
  document.addEventListener('keydown',function(e){
   if(e.key==='ArrowLeft')show(i-1);else if(e.key==='ArrowRight')show(i+1);else if(e.key==='Escape')close();
  });
  var sx=null;[stage,lb].forEach(function(el){
   el.addEventListener('touchstart',function(e){sx=e.touches[0].clientX},{passive:true});
   el.addEventListener('touchend',function(e){if(sx===null)return;var dx=e.changedTouches[0].clientX-sx;
    if(Math.abs(dx)>45){show(i+(dx<0?1:-1))}sx=null},{passive:true});
  });
  if(thumbs.length<2){$$('.nav').forEach(function(b){b.style.display='none'})}
  show(0);
 }
 var sh=$('#share');
 if(sh)sh.addEventListener('click',function(){
  var d={title:document.title,url:location.href};
  if(navigator.share){navigator.share(d).catch(function(){})}
  else if(navigator.clipboard){navigator.clipboard.writeText(d.url);sh.textContent=lang==='af'?'Skakel gekopieer ✓':'Link copied ✓'}
 });
 setLang(lang);
})();
