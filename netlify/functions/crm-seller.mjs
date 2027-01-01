// netlify/functions/crm-seller.mjs - separate seller/property assessment intake; does not modify crm-lead.mjs
const SITE_ID=process.env.CRM_SITE_ID||'southernedgecollective.sharepoint.com,655cabc1-5896-43f4-8032-55aaa500e3d4,ce846677-12c0-41b9-92f5-f31b4bc6ea4d';
const root=`https://graph.microsoft.com/v1.0/sites/${SITE_ID}`;
const norm=x=>String(x??'').toLowerCase().replace(/[^a-z0-9]/g,'');
const clean=(x,n=120)=>String(x??'').replace(/\s+/g,' ').trim().slice(0,n);
const phone=x=>{let d=String(x||'').replace(/\D/g,'');return d.startsWith('0')?'27'+d.slice(1):d};
const reply=(code,body)=>new Response(JSON.stringify(body),{status:code,headers:{'Content-Type':'application/json','Cache-Control':'no-store'}});
async function token(){const {CRM_TENANT_ID:t,CRM_CLIENT_ID:c,CRM_CLIENT_SECRET:s}=process.env;if(!t||!c||!s)throw Error('Missing CRM credentials');const r=await fetch(`https://login.microsoftonline.com/${t}/oauth2/v2.0/token`,{method:'POST',headers:{'Content-Type':'application/x-www-form-urlencoded'},body:new URLSearchParams({client_id:c,client_secret:s,grant_type:'client_credentials',scope:'https://graph.microsoft.com/.default'})});const b=await r.json();if(!r.ok)throw Error('Token request failed');return b.access_token}
async function api(t,path,method='GET',body){const r=await fetch(path.startsWith('https:')?path:root+path,{method,headers:{Authorization:`Bearer ${t}`,'Content-Type':'application/json'},body:body?JSON.stringify(body):undefined});const txt=await r.text();if(!r.ok)throw Error(`${method} ${path.split('?')[0]} ${r.status} ${txt.slice(0,180)}`);return txt?JSON.parse(txt):{}}
async function pages(t,path){let result=[];for(let n=0;path&&n<30;n++){const x=await api(t,path);result.push(...(x.value||[]));path=x['@odata.nextLink']||null}return result}
function column(cols,...names){return cols.find(c=>names.some(n=>norm(n)===norm(c.name)||norm(n)===norm(c.displayName)))}
function field(c,v){if(!c||v===undefined||v===null||v==='')return {};if(c.number||c.currency)return Number.isFinite(Number(v))?{[c.name]:Number(v)}:{};if(c.boolean)return {[c.name]:Boolean(v)};if(c.choice){const chosen=(c.choice.choices||[]).find(x=>norm(x)===norm(v));return chosen?{[c.name]:chosen}:{};}if(c.lookup)return {[`${c.name}LookupId`]:Number(v)};return {[c.name]:String(v).slice(0,c.text?.allowMultipleLines?4000:255)}}
function fields(cols,pairs){return Object.assign({},...pairs.map(([names,value])=>field(column(cols,...names),value)))}
async function save(t,listId,title,values){return api(t,`/lists/${listId}/items`,'POST',{fields:{Title:clean(title,250),...values}})}
export default async function(request){if(request.method!=='POST')return reply(405,{ok:false,error:'Method not allowed'});let b;try{b=await request.json()}catch{return reply(400,{ok:false,error:'Invalid JSON'})}
if(b.company||(+b.elapsed>0&&+b.elapsed<1500))return reply(200,{ok:true,saved:false,error:'Request not accepted'});
const p={firstName:clean(b.firstName,60),lastName:clean(b.lastName,60),email:clean(b.email,120).toLowerCase(),mobile:clean(b.mobile,20)};
const kind=clean(b.enquiryType),address=clean(b.address,200),town=clean(b.town,80),propertyType=clean(b.propertyType,80);
if(!['Seller enquiry','Property assessment request','Considering selling'].includes(kind)||!p.firstName||!address||!town||!propertyType||!b.consent||(!p.email&&!p.mobile))return reply(400,{ok:false,error:'Please complete all required fields and consent.'});
if(p.email&&!/^[^\s@]+@[^\s@]+\.[a-z]{2,}$/i.test(p.email))return reply(400,{ok:false,error:'Invalid email address'});
if(p.mobile&&phone(p.mobile).length<9)return reply(400,{ok:false,error:'Invalid mobile number'});
try{const t=await token();const ls=await pages(t,'/lists?$select=id,displayName,name&$top=200');const list=(...names)=>ls.find(l=>names.some(n=>norm(n)===norm(l.displayName)||norm(n)===norm(l.name)));
const leads=list('Leads & Contacts','Leads Contacts','LeadsContacts');const activity=list('Activity Log','ActivityLog');if(!leads||!activity)throw Error('Required Leads & Contacts or Activity Log list missing');
const [lc,ac,contacts]=await Promise.all([pages(t,`/lists/${leads.id}/columns`),pages(t,`/lists/${activity.id}/columns`),pages(t,`/lists/${leads.id}/items?$expand=fields&$top=500`)]);
const e=column(lc,'Email','EmailAddress'),m=column(lc,'Mobile','MobileNumber','Phone');const pk=phone(p.mobile).slice(-9);
const found=contacts.find(x=>{const f=x.fields||{};return (p.email&&e&&String(f[e.name]||'').toLowerCase().trim()===p.email)||(pk&&m&&phone(f[m.name]).slice(-9)===pk)});
let contactId=found?.id;
if(!contactId){const created=await save(t,leads.id,`${p.firstName} ${p.lastName}`,fields(lc,[[['FirstName','First Name'],p.firstName],[['Surname','LastName','Last Name'],p.lastName],[['Email','EmailAddress'],p.email],[['Mobile','MobileNumber'],p.mobile],[['Source'],`Website - ${kind}`],[['Status'],'New']]));contactId=created.id;}
const details=[`Enquiry: ${kind}`,`Contact: ${p.firstName} ${p.lastName}`,`Email: ${p.email}`,`Mobile: ${p.mobile}`,`Property: ${address}, ${town}`,`Type: ${propertyType}`,`Bedrooms: ${clean(b.beds)}`,`Bathrooms: ${clean(b.baths)}`,`Expected price: ${clean(b.price)}`,`Timeline: ${clean(b.timeline)}`,`Preferred contact: ${clean(b.channel)}`,`Notes: ${clean(b.notes,1000)}`,`Consent: website seller/property assessment enquiry, ${new Date().toISOString()}`].join('\n');
const lookup=ac.find(c=>c.lookup&&String(c.lookup.listId).toLowerCase()===String(leads.id).toLowerCase());
const data=fields(ac,[[['Notes','Description','Details','Comments'],details],[['Source'],'Website - Seller / Property Assessment'],[['Type','ActivityType','Category'],kind],[['Date','ActivityDate'],new Date().toISOString()]]);
if(lookup)Object.assign(data,field(lookup,contactId));
await save(t,activity.id,`${kind}: ${p.firstName} ${p.lastName} - ${town}`,data);
return reply(200,{ok:true,saved:true});
}catch(err){console.error('seller intake failed:',err.message);return reply(503,{ok:false,saved:false,error:'Unable to save your enquiry right now. Please WhatsApp Deaudette.'})}}
