
(function(){
 var $=function(s,c){return (c||document).querySelector(s)},$$=function(s,c){return [].slice.call((c||document).querySelectorAll(s))};
 /* ---------- overview filters ---------- */
 var grid=$('#grid');
 if(grid){
  var cards=$$('.card',grid),state={area:'all',type:'all',sort:'price-asc',q:'',beds:0,max:0};
  var cnt=$('#count'),empty=$('#empty');
  function apply(){
   var shown=0;
   cards.forEach(function(c){
    var ok=(state.area==='all'||c.dataset.area===state.area)&&(state.type==='all'||c.dataset.type===state.type)
     &&(!state.beds||(+c.dataset.beds||0)>=state.beds)&&(!state.max||(+c.dataset.price>0&&+c.dataset.price<=state.max))
     &&(!state.q||c.dataset.search.indexOf(state.q)>-1);
    c.style.display=ok?'':'none';if(ok)shown++;
   });
   var vis=cards.filter(function(c){return c.style.display!=='none'});
   vis.sort(function(a,b){
    if(state.sort==='price-asc')return (+a.dataset.price||9e12)-(+b.dataset.price||9e12);
    if(state.sort==='price-desc')return (+b.dataset.price||0)-(+a.dataset.price||0);
    return (b.dataset.date||'').localeCompare(a.dataset.date||'');
   }).forEach(function(c){grid.appendChild(c)});
   cnt.textContent=shown+(shown===1?' property':' properties');
   empty.style.display=shown?'none':'block';
  }
  $$('.chips').forEach(function(box){
   box.addEventListener('click',function(e){
    var b=e.target.closest('.chip');if(!b)return;
    $$('.chip',box).forEach(function(x){x.classList.remove('on')});b.classList.add('on');
    state[box.dataset.k]=b.dataset.v;apply();
   });
  });
  $('#sort').addEventListener('change',function(e){state.sort=e.target.value;apply()});
  $('#beds').addEventListener('change',function(e){state.beds=+e.target.value;apply()});
  $('#max').addEventListener('change',function(e){state.max=+e.target.value;apply()});
  $('#q').addEventListener('input',function(e){state.q=e.target.value.toLowerCase().trim();apply()});
  apply();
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
    if(Math.abs(dx)>45){show(i+(dx<0?1:-1));e.preventDefault&&0}sx=null},{passive:true});
  });
  if(thumbs.length<2){$$('.nav').forEach(function(b){b.style.display='none'})}
  show(0);
 }
 var sh=$('#share');
 if(sh)sh.addEventListener('click',function(){
  var d={title:document.title,url:location.href};
  if(navigator.share){navigator.share(d).catch(function(){})}
  else if(navigator.clipboard){navigator.clipboard.writeText(d.url);sh.textContent='Link copied ✓'}
 });
})();
