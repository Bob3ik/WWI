'use strict';
const $=s=>document.querySelector(s), $$=s=>Array.from(document.querySelectorAll(s));
const el=id=>document.getElementById(id);
const esc=s=>String(s??'').replace(/[<>"'&]/g,a=>({'<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;','&':'&amp;'}[a]));
const icon=(k,n=18,fill=false,c='')=>`<svg class="${c}" width="${n}" height="${n}" viewBox="0 0 24 24" fill="${fill?'currentColor':'none'}" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[k]||''}</svg>`;
const s={page:'movies',conf:{lang:'ru'},jobs:[],library:[],movies:[],favorites:[],ratings:[],watchlist:[],topMovies:[],profileFolder:'',homeBusy:false,homeError:false,homeMore:false,profile:{top:[],bio:'',avatar:'',rev:0},remote:[],query:'',genre:'',year:'',sort:'default',loading:false};
let api,serial=0,searchTimer,toastTimer,dialogId='',selected=0,versions=[],menuCb,polling=false;
const t=(ru,en)=>s.conf.lang==='ru'?ru:en;
const lang=()=>s.conf.lang;
const fields=()=>({
 movies:t('Кино','Movies'),library:t('Библиотека','Library'),active:t('Активные','Active'),paused:t('Ожидание','Paused'),settings:t('Настройки','Settings'),profile:t('Профиль','Profile'),
 animation:t('Мультфильм','Animation'),adventure:t('Приключения','Adventure'),action:t('Боевик','Action'),drama:t('Драма','Drama'),scifi:t('Фантастика','Sci-fi'),
 fantasy:t('Фэнтези','Fantasy'),comedy:t('Комедия','Comedy'),horror:t('Ужасы','Horror'),crime:t('Детектив','Mystery'),romance:t('Мелодрама','Romance'),classic:t('Классика','Classics'),
 history:t('История','History'),war:t('Военный','War'),western:t('Вестерн','Western'),family:t('Семейный','Family'),doc:t('Документальный','Documentary'),thriller:t('Триллер','Thriller'),
 default:t('По умолчанию','Default order'),az:t('По названию','Title A–Z'),new:t('Сначала новые','Newest first'),old:t('Сначала старые','Oldest first'),
 genre:t('Все жанры','All genres'),year:t('Все годы','All years'),fav:t('Избранное','Favorites'),play:t('Смотреть','Play'),choose:t('Скачать','Download'),
 read:t('Не удалось записать файл. Проверьте папку загрузок и свободное место.','Could not save this file. Check the folder and free space.'),
 audio:t('Выбранная звуковая дорожка отсутствует. Выбери другое издание.','Selected audio track is missing. Choose another release.'),
 subs:t('Русские субтитры для этой копии недоступны. Выбери другое издание.','Russian subtitles are unavailable for this release. Choose another release.'),
 media:t('Не удалось подготовить видео для плеера.','Video preparation failed.'),
 media_setup:t('Не удалось загрузить компоненты плеера. Проверьте подключение и повторите попытку.','Could not download playback components. Check your connection and try again.'),
 bundle:t('В раздаче несколько фильмов. Выбери отдельное издание.','This torrent contains multiple films. Choose an individual release.'),
 release:t('В раздаче не удалось подтвердить видеофайл.','The video file could not be verified in this release.'),
 metadata:t('Получение списка файлов…','Retrieving torrent metadata…'),
 integrity:t('Файл не прошёл проверку целостности.','File verification failed.'),
 network:t('Источник не отвечает. Проверьте подключение и повторите попытку.','Source unavailable. Check your connection and try again.'),
 space:t('Недостаточно места в папке загрузок.','Insufficient disk space in your download folder.'),
 stream_busy:t('Закрой онлайн-плеер перед скачиванием этой раздачи','Close the online player before downloading this release'),
 queued:t('Эта раздача уже в очереди','Release already queued'),installed:t('Фильм уже в библиотеке','Already in your library'),
 connecting:t('Подключение…','Connecting…'),checking:t('Проверяем скачанные части…','Checking downloaded pieces…'),
 loading:t('Загрузка','Downloading'),verifying:t('Проверка и подготовка видео…','Verifying and preparing video…')
});
const tr=k=>fields()[k]||k;
const bytes=b=>{let i=0;while(b>=1024&&i<4){i++;b/=1024}return b.toLocaleString(lang(),{maximumFractionDigits:i===3&&b<10?2:b>=100?0:1})+' '+t(['Б','КБ','МБ','ГБ','ТБ'],['B','KB','MB','GB','TB'])[i]};
const mins=d=>d?Math.max(1,Math.round(d/60))+t(' мин',' min'):'';
const clock=d=>{d=Math.floor(d)||0;return (d>=3600?Math.floor(d/3600)+':':'')+String(Math.floor(d%3600/60)).padStart(d>=3600?2:1,0)+':'+String(d%60).padStart(2,0)};
const resolutionLabel=label=>label==='Video'?t('Разрешение не указано','Resolution not listed'):label;
const meta=xs=>`<div class="meta">${xs.filter(Boolean).map(esc).join('<i></i>')}</div>`;
const btn=(a,ic,text='',c='btn',tip='',data='')=>`<button class="${c}" data-a="${a}" ${tip?'title="'+esc(tip)+'" aria-label="'+esc(tip)+'"':''} ${data}>${ic?icon(ic,c.startsWith('nav')?20:18):''}${text?'<span>'+esc(text)+'</span>':''}</button>`;
const loadIcon=()=>icon('loader-circle',20,false,'spin');
const movie=id=>s.page==='library'&&lib(id)?lib(id).m:[...s.remote,...s.movies,...s.favorites,...s.watchlist,...s.topMovies,...s.ratings.map(x=>x.m),...s.library.map(j=>j.m),...s.jobs.map(j=>j.m)].find(m=>m.id===id);
const lib=id=>s.library.find(j=>j.id===id);
const job=id=>s.jobs.find(j=>j.id===id||j.m.base===id);
const filmKey=id=>movie(id)?.base||id;
const fav=id=>s.favorites.some(m=>m.id===filmKey(id));
const nick=()=>s.profile.nick||t('Гость','Guest');
const ratingFor=m=>s.ratings.find(x=>(x.m.imdb||x.m.base||x.m.id)===(m.imdb||m.base||m.id))?.score;
const count=page=>s.jobs.filter(j=>j.status===page).length;
const star='★';
ICONS.star='<path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1.1 6.2-5.6-2.9-5.6 2.9 1.1-6.2L3 9.6l6.2-.9z"/>';
const saveBtn=id=>`<button class="square ${fav(id)?'saved':''}" data-a="favorite" aria-pressed="${fav(id)}" title="${fav(id)?t('Убрать из избранного','Remove from favorites'):t('В избранное','Add to favorites')}">${icon('heart',18,fav(id))}</button>`;
function toast(txt,a='',caption=''){
 clearTimeout(toastTimer);
 el('toast').innerHTML=icon('circle-check',20)+'<span>'+esc(txt)+'</span>'+(a?btn(a,'',caption,'link'):'');
 el('toast').hidden=false;
 toastTimer=setTimeout(()=>el('toast').hidden=true,4400);
}
function merge(d){
 const {events,...values}=d;
 Object.assign(s,values);
 if(events?.length&&s.conf.notify){
  const book=lib(events.at(-1));if(book)toast(t('Загрузка завершена · ','Download complete · ')+displayName(book.m),'library',tr('library'));
 }
}
const systemTheme=matchMedia('(prefers-color-scheme:dark)');
const appearanceTheme=()=>s.conf.theme==='auto'?(systemTheme.matches?'dark':'light'):(s.conf.theme||'light');
function theme(){
 document.documentElement.lang=lang();
 document.documentElement.classList.toggle('no-animations',s.conf.animations===false);
 const root=document.documentElement;
 const current=appearanceTheme();
 root.classList.toggle('dark',current==='dark'||current==='chalk');
 root.dataset.theme=current;
 root.style.setProperty('--gradient-start',s.conf.gradient_start||'#6744df');
 root.style.setProperty('--gradient-end',s.conf.gradient_end||'#e6408a');
 document.documentElement.style.setProperty('--scale',s.conf.scale/100);
}
systemTheme.onchange=theme;
function avatar(profile=s.profile){
 return profile.avatar?`<img class="avatar" alt="" src="avatar?v=${Number(profile.rev)}">`:`<span class="avatar default-avatar">${icon('user-round',20)}</span>`;
}
function nav(){
 const n=(p,i,k)=>`<button class="nav ${s.page===p?'sel':''}" data-a="${p}" title="${esc(tr(p))}">${icon(i,20)}<span>${tr(p)}</span>${k==null?'':'<b>'+k+'</b>'}</button>`;
 el('nav').innerHTML=`<div class="group">${t('Медиатека','Media')}</div>${n('movies','clapperboard')}${n('library','library-big',s.library.length)}
  <div class="group second">${t('Загрузчик','Downloads')}</div>${n('active','arrow-down-to-line',count('active'))}${n('paused','circle-pause',count('paused'))}`;
 const d=s.disk;
 el('profileNav').innerHTML=`<button class="nav profile-nav ${s.page==='profile'?'sel':''}" data-a="profile" title="${esc(nick())}">${avatar()}<span class="trunc">${esc(nick())}</span></button>`;
 el('bottom').innerHTML=n('settings','settings')+(d?.total?`<button class="disk" data-a="folderOpen" title="${esc(s.conf.folder)}"><span>${icon('hard-drive',17)}${t('Диск','Drive')} ${esc(d.drive)}</span><div class="bar"><i style="width:${(1-d.free/d.total)*100}%"></i></div>${t('Свободно ','Free ')}${bytes(d.free)} ${t('из','of')} ${bytes(d.total)}</button>`:'');
}
function header(){
 const brows=['movies','library','profile'].includes(s.page);
 el('head').innerHTML=`<h1>${esc(s.page==='profile'?nick():tr(s.page))}</h1>${!['settings','movies'].includes(s.page)?'<span class="num" id="num"></span>':''}`+(brows?`
 <label class="find">${icon('search',20)}<input id="find" autocomplete="off" spellcheck="false" maxlength="85" placeholder="${s.page==='movies'?t('Поиск фильмов','Search movies'):s.page==='profile'?t('Поиск в папке','Search folder'):t('Поиск в библиотеке','Search library')}" value="${esc(s.query)}"><kbd id="keys">Ctrl K</kbd>${btn('clear','x','','icon',t('Очистить','Clear'),'id="clear"')}</label>`:'');
 if(brows)el('find').oninput=e=>query(e.target.value);
}
const chip=(a,ic,value,on=false,expand=true,cl='')=>`<button class="chip ${cl} ${on?'chosen':''}" data-a="${a}">${ic?icon(ic,16):''}<span class="${cl?'hidesmall':a==='fav'?'hide-xs':''}">${esc(value)}</span>${expand?icon('chevron-down',14):''}</button>`;
function tools(){
 const view=`<div class="tabs">${btn('list','list','',s.conf.view==='list'?'on':'',t('Список','List'))}${btn('grid','layout-grid','',s.conf.view==='grid'?'on':'',t('Сетка','Grid'))}</div>`;
 const sort=chip('sort','arrow-down-wide-narrow',tr(s.sort),false,true,'sort');
 const spacer='<div class="spacer"></div>';
 const hide=`<label class="hide-card-controls"><input id="hideCardControls" type="checkbox" ${s.conf.hide_card_controls?'checked':''}><span>${t('Скрыть интерфейс','Hide card controls')}</span></label>`;
 const display=`<div class="display-tools">${hide}${sort}${view}</div>`;
 const libpage=btn('local','plus',t('Добавить видео','Add videos'),'btn')+spacer+display;
 const mov=chip('genre','sliders-horizontal',tr(s.genre||'genre'),!!s.genre)+chip('year','calendar-days',s.year||tr('year'),!!s.year)+spacer+display;
 const isActive=s.page==='active';
 const queue=count(s.page)?btn('all',isActive?'pause':'play',isActive?t('Приостановить все','Pause all'):t('Продолжить все','Resume all')):'';
 el('tools').innerHTML=s.page==='settings'?'':`<div class="toolbar">${s.page==='movies'?mov:s.page==='library'?libpage:s.page==='profile'?spacer+display:spacer+queue}</div>`;
 const toggle=el('hideCardControls');
 if(toggle)toggle.onchange=async()=>{
  await config('hide_card_controls',toggle.checked);
  el('hideCardControls')?.focus();
 };
}
function draw(reset=false){
 theme();nav();header();tools();content();
 if(reset)el('scroll').scrollTop=0;
}
async function go(p){
 closeMenu();el('modal').close();el('toast').hidden=true;
 clearTimeout(searchTimer);serial++;
 Object.assign(s,{page:p,profileFolder:'',genre:'',year:'',query:'',sort:'default',errors:[],remote:[],loading:false,err:false,more:false});
 merge(await api.state(true));draw(true);
}
function query(q){
 s.query=q;s.remote=[];s.more=false;s.err=false;s.errors=[];s.loading=false;
 tools();
 const ticket=++serial;
 clearTimeout(searchTimer);
 if(q.trim().length>=1&&s.page==='movies'){
  s.loading=true;
  searchTimer=setTimeout(()=>search(ticket,1),480);
 }
 content();el('scroll').scrollTop=0;
}
async function search(ticket,page){
 if(ticket!==serial)return;
 searchTimer=null;s.loading=true;s.err=false;content();
 try{
  const result=await api.search(s.query,page);
  if(ticket!==serial)return;
  s.err=!!result.error;s.errors=result.errors||[];
  if(!s.err){
   const ids=new Set(s.remote.map(m=>m.id));
   if(page===1)s.remote=result.items;else s.remote.push(...result.items.filter(m=>!ids.has(m.id)));
   s.more=result.more;s.next=page+1;
  }
 }catch(e){if(ticket===serial)s.err=true}
 finally{if(ticket===serial){s.loading=false;content()}}
}
function displayName(m){
 const name=m[lang()]||m.en||m.ru,original=m.original||m.en;
 return lang()==='ru'&&original&&norm(original)!==norm(name)?name+' ('+original+')':name;
}
function release(m){
 if(!m.date)return m.year||'';
 const day=new Date(m.date+'T12:00:00Z');
 if(isNaN(day))return m.year||'';
 return day.toLocaleDateString(t('ru-RU','en-US'),{day:'numeric',month:'long',year:'numeric',timeZone:'UTC'});
}
const needsDetails=m=>m&&m.source!=='local'&&(m.info||!Object.hasOwn(m,'imdb_rating'));
const pendingInfo=new Set();
let liveObserver;
function fetchVisible(){
 liveObserver?.disconnect();
 if(!['movies','library','profile','active','paused'].includes(s.page))return;
 const mark=serial;
 liveObserver=new IntersectionObserver(entries=>{
  for(const entry of entries){
   if(!entry.isIntersecting)continue;
   liveObserver.unobserve(entry.target);
   const id=entry.target.dataset.id;
   const obj=movie(id);
   if(needsDetails(obj))enrichOne(obj,mark);
  }
 },{root:el('scroll'),rootMargin:'200px'});
 $$('article[data-id]').forEach(x=>{if(needsDetails(movie(x.dataset.id)))liveObserver.observe(x)});
 if(s.genre)s.remote.filter(m=>m.info).forEach(m=>enrichOne(m,mark));
}
async function enrichOne(obj,mark){
 const key=mark+':'+obj.id;
 if(pendingInfo.has(key))return;
 pendingInfo.add(key);
 try{
  const fresh=await api.details(obj.id);
  if(mark!==serial)return;
  Object.assign(obj,fresh);
  if(!Object.hasOwn(obj,'imdb_rating'))obj.imdb_rating=null;
  if(obj.info)obj.info=false;
  if(dialogId===obj.id&&el('modal').open){
   const heading=el('modal').querySelector('.detail .title');
   if(heading)heading.outerHTML=title(obj);
  }
  if(s.genre){content();return}
  const elem=$$('article[data-id]').find(el=>el.dataset.id===obj.id);
  if(elem){
   const template=document.createElement('template');
   template.innerHTML=elem.classList.contains('task')?task(job(obj.id)):film(obj);
   const copy=template.content.firstElementChild;
   const part=elem.classList.contains('tile')?'.tile-details':'.about';
   elem.querySelector(part)?.replaceWith(copy.querySelector(part));
  }
 }catch(e){console.warn('Details unavailable')}
 finally{pendingInfo.delete(key)}
}
function cover(m,pos){
 const url=m.art?encodeURIComponent(m.art):m.source!=='local'||lib(m.id)?.exists?'thumb/'+encodeURIComponent(m.id):null;
 return `<div class="cover">${icon(m.source==='local'?'file-video':'film',32)}${url?`<img alt="${esc(displayName(m))}" src="${url}" loading="${m.art?'eager':'lazy'}" decoding="async" draggable="false">`:''}${pos?.[0]>0?'<div class="bar"><i style="width:'+Math.min(100,100*pos[0]/pos[1])+'%"></i></div>':''}</div>`;
}
document.addEventListener('error',e=>{if(e.target instanceof HTMLImageElement)e.target.hidden=true},true);
function imdbBadge(m){
 const rating=m.imdb_rating;
 if(!Number.isFinite(rating))return '';
 const score=rating.toLocaleString(lang(),{minimumFractionDigits:1,maximumFractionDigits:1});
 return `<span class="movie-score"><span aria-hidden="true">${star}</span> ${esc(score)}<small> / 10</small></span>`;
}
const title=m=>`<div class="title"><h2>${esc(displayName(m))}</h2>${imdbBadge(m)}${m.age?`<span class="age" title="${t('Возрастная рекомендация WWI','WWI age suggestion')}">${esc(m.age)}</span>`:''}</div>`;
const info=m=>meta([m.year,mins(m.duration),m.genres.map(tr).join(', ')]);
const desc=m=>esc(t(m.sr,m.se)||(m.info?t('Загружаем описание…','Loading details…'):t('Описание не указано.','No synopsis available.')));
const maker=m=>t(m.dr,m.de)||m.source;
const credit=m=>(m.wiki&&lang()==='ru')?(s.conf.hide_card_controls?'<span class="credit">Википедия · CC BY-SA</span>':'<span class="credit"><button data-a="wiki" title="Открыть статью и список авторов">Википедия</button> · <button data-a="licence" title="Сокращённый текст, лицензия CC BY-SA 4.0">CC BY-SA</button></span>'):'';
function watchlistButton(id){
 const chosen=s.watchlist.some(m=>m.id===filmKey(id));
 const label=chosen?t('Убрать из списка просмотра','Remove from watchlist'):t('Добавить в список просмотра','Add to watchlist');
 return `<button class="square ${chosen?'saved':''}" data-a="watchlist" aria-pressed="${chosen}" title="${esc(label)}" aria-label="${esc(label)}">${icon('bookmark',18,chosen)}</button>`;
}
function topButton(id){
 const chosen=s.profile.top.includes(filmKey(id));
 const label=chosen?t('Убрать из любимых','Remove from top 10'):t('Добавить в самые любимые','Add to top 10');
 return `<button class="square top-pick ${chosen?'saved':''}" data-a="top" aria-pressed="${chosen}" title="${label}" aria-label="${label}">${icon('star',18,chosen)}</button>`;
}
const folders=()=>[
 ['favorites',tr('fav'),s.favorites],
 ['watchlist',t('Список просмотра','Watchlist'),s.watchlist],
 ['ratings',t('Мои оценки','My ratings'),s.ratings.map(x=>x.m)]
];
function profilePanel(){
 const profile=s.profile;
 const picks=Array.from({length:10},(_,i)=>s.topMovies.find(m=>m.id===profile.top[i]));
 const summary=profile.bio||t('Место для вашей цитаты','A place for your quote');
 return `<section class="profile-panel">
  <div class="profile-card">${avatar()}<div class="profile-copy"><h2>${esc(nick())}</h2><p>${esc(summary)}</p></div>
  ${btn('profile-edit','settings',t('Редактировать','Edit'))}</div>
  <div class="profile-top-heading"><h2>${t('Топ-10 фильмов','Top 10 movies')}</h2><span>${picks.filter(Boolean).length} / 10</span></div>
  <div class="profile-top">${picks.map(m=>m?`<article data-id="${esc(m.id)}" ${cardAttributes(m)}>
  ${cover(m)}${s.conf.hide_card_controls?'':topButton(m.id)}<div class="profile-movie-title" title="${esc(displayName(m))}">${esc(displayName(m))}</div></article>`:
  `<div class="top-slot"><span aria-hidden="true">${star}</span>${t('Нажмите ★, чтобы добавить фильм в самые любимые','Press ★ to add a movie to your top ten')}</div>`).join('')}</div>
  <div class="profile-folders">${folders().map(([key,label,rows])=>btn('profile-folder','folder',label+' · '+rows.length,'btn '+(key===s.profileFolder?'primary':''),'',
  'data-folder="'+key+'" aria-pressed="'+(key===s.profileFolder)+'"')).join('')}</div></section>`;
}
function cardAttributes(m){
 return `data-a="open" tabindex="0" role="button" aria-label="${esc(displayName(m))}"`;
}
function film(m){
 const id=esc(m.id),j=job(m.id),b=lib(m.id),inLib=s.page==='library',online=!!b?.online;
 const attrs=`data-id="${id}" ${cardAttributes(m)}`;
 const own=ratingFor(m);
 const rateLabel=own?t('Изменить личную оценку','Change personal rating'):t('Поставить личную оценку','Set personal rating');
 const score=btn('rate','badge-check',own?own+' / 10':'','square personal-rating'+(own?' has-score':''),rateLabel);
 const likes=saveBtn(m.id)+watchlistButton(m.id),top=topButton(m.id);
 const local=m.source==='local';
 const downloadLabel=j?t('Открыть загрузку','Open download'):local?t('Фильм добавлен с компьютера','Video added from your computer'):tr('choose');
 const download=(grid)=>btn(j?.status||'variants','download',grid?'':tr('choose'),grid?'square':'btn card-download',downloadLabel,local?'disabled':'');
 if(s.conf.view==='grid'){
  const controls=s.conf.hide_card_controls?'':`<div class="tile-actions">${likes}${top}${download(true)}</div><div class="tile-footer">${score}</div>`;
  return `<article class="tile" ${attrs}><div class="tile-poster">${cover(m,b?.position)}${controls}</div><div class="tile-details"><h3 title="${esc(displayName(m))}">${esc(displayName(m))}</h3>${meta([inLib?release(m):m.year,b?.h?b.h+'p':resolutionLabel(b?.label)||mins(m.duration),online?t('Онлайн','Online'):b?bytes(b.size):m.age])}${imdbBadge(m)}</div></article>`;
 }
 const playLabel=b?.position[0]>0?t('Продолжить','Resume'):tr('play');
 const watch=b?.exists?btn('play','play',playLabel,'btn primary card-watch'):
  local&&b?btn('folderOpen','folder-open',t('Папка','Folder'),'btn card-watch'):
  btn('watch-options','play',tr('play'),'btn primary card-watch','',j?'disabled':'');
 const extra=inLib?[release(m),b.w&&b.h?b.w+' × '+b.h:resolutionLabel(b.label),b.size?bytes(b.size):'',b.mode?modeLabel(b.mode):'',b.position[0]>0?clock(b.position[0])+' / '+clock(b.position[1]):'',online?t('Онлайн','Online'):b.exists?'':t('Файл не найден','Missing file')]:null;
 const by=inLib&&!online?`<div class="by" title="${esc(b.path)}">${icon('folder',16)}<span class="trunc" style="max-width:80%">${esc(b.path)}</span>${credit(m)}</div>`:
 `<div class="by" title="${t('Режиссёр или студия','Director or studio')}">${icon('video',16)}${esc(maker(m))}${credit(m)}</div>`;
 const rate=btn('rate',own?'circle-check':'badge-check','','square row-rate'+(own?' saved':''),rateLabel);
 const scoreBlock=own?btn('rate','circle-check',own+' / 10','square personal-rating row-score',rateLabel):'';
 return `<article class="row ${own&&!s.conf.hide_card_controls?'has-personal-score':''}" ${attrs}>${cover(m,b?.position)}<div class="about">${title(m)}${inLib?meta(extra):info(m)}<p>${m.source==='local'?'':desc(m)}</p>${by}</div>
 ${s.conf.hide_card_controls?'':`<div class="actions row-film-actions">${watch}${likes}${download(false)}${top}${rate}</div>${scoreBlock}`}</article>`;
}
function empty(i,h,d,a='',button=''){
 return `<div class="empty"><div class="symbol">${icon(i,33)}</div><h2>${h}</h2><p>${d}</p>${a?btn(a,'',button,'btn soft'):''}</div>`;
}
const norm=v=>v.toLowerCase().replace(/ё/g,'е').replace(/[^\p{L}\p{N}]+/gu,' ').trim();
function content(){
 const area=el('content'),p=s.page;
 if(p==='settings'){area.innerHTML=settings();return}
 if(['active','paused'].includes(p)){
  const items=s.jobs.filter(j=>j.status===p);
  el('num').textContent=items.length;
  area.innerHTML=items.map(task).join('')||empty(p==='active'?'arrow-down-to-line':'circle-pause',p==='active'?t('Нет активных загрузок','No active downloads'):t('Нет загрузок на паузе','No paused downloads'),p==='active'?t('Выберите фильм и качество видео в разделе «Кино».','Choose a movie and video quality in Movies.'):t('Здесь появятся загрузки, которые вы приостановите.','When you pause a download, it will appear here.'),'movies',t('Перейти в кино','Browse movies'));fetchVisible();return
 }
 el('keys').hidden=!!s.query;el('clear').hidden=!s.query;
 const q=norm(s.query);
 const local=p==='library';
 const inProfile=p==='profile';
 const items=(local?s.library.map(j=>j.m):inProfile?(folders().find(([key])=>key===s.profileFolder)?.[2]||[]):s.movies).filter(m=>!q||norm([m.ru,m.en,m.original,m.dr,m.de,m.year,m.id==='ia-TheGeneral'?'генерал паровоз':'',m.id,m.id==='big-buck-bunny'?'большой кролик бак банни':''].join(' ')).includes(q));
 if(p==='movies'&&s.remote.length){
  const found=new Set(s.remote.map(x=>x.id));
  items.splice(0,items.length,...s.remote,...items.filter(x=>!found.has(x.id)));
 }
 let filtered=items.filter(m=> (!s.genre||m.genres.includes(s.genre)||s.genre==='classic'&&m.source==='Internet Archive')&&(!s.year||+m.year>=+s.year.slice(0,4)&&+m.year<+s.year.slice(0,4)+10));
 if(s.sort==='az')filtered.sort((a,b)=>a[lang()].localeCompare(b[lang()],lang()));
 if(s.sort==='new'||s.sort==='old')filtered.sort((a,b)=>(s.sort==='new'?-1:1)*(Number(a.year)-Number(b.year)));
 if(el('num'))el('num').textContent=filtered.length+(s.more?'+':'');
 let markup=`<div class="${s.conf.view==='list'?'rows':'tiles'}">${filtered.map(film).join('')}</div>`;
 if(!q&&p==='movies'&&s.homeBusy&&!filtered.length)markup='<div class="center home-status" role="status">'+loadIcon()+' '+t('Загружаем каталог…','Loading the catalog…')+'</div>';
 else if(!q&&p==='movies'&&s.homeError&&!s.movies.length)markup=empty('wifi-off',t('Каталог временно недоступен','Catalog unavailable'),t('Проверь подключение и повтори загрузку.','Check your connection and try again.'),'retry-home',t('Повторить','Retry'));
 else if(!filtered.length&&!s.loading){
  if(local&&!s.library.length)markup=empty('library-big',t('Ваша библиотека пока пуста','Your library is empty'),t('Здесь появятся скачанные фильмы и фильмы, которые ты смотрел онлайн.','Downloaded movies and movies you watch online will appear here.'),'movies',t('Выбрать фильм','Browse movies'));
  else if(inProfile)markup=s.profileFolder?empty('folder',t('Папка пуста','Folder is empty'),''):'';
  else markup=empty('search',t('Ничего не найдено','No matches'),local||inProfile?t('Проверь название фильма.','Check the movie title.'):t('Попробуй оригинальное название или другой год. В выдаче отображаются фильмы с раздачами.','Try the original title or a different year. Results include titles with releases.'),'reset',t('Сбросить поиск','Clear search'));
 }
 if(s.loading)markup+='<div class="center">'+loadIcon()+' '+t('Ищем подходящий фильм...','Searching for a matching film...')+'</div>';
 else if(s.err)markup+='<div class="center">'+t('Поиск временно недоступен','Search unavailable')+' '+btn('more','refresh-cw',t('Повторить','Retry'))+'</div>';
 else if(s.more)markup+='<div class="center">'+btn('more','plus',t('Показать ещё','Load more'))+'</div>';
 if(!s.loading&&s.errors?.length)markup+='<div class="center">'+t('Нет ответа от ','No response from ')+esc(s.errors.join(', '))+' '+btn('more','refresh-cw',t('Повторить','Retry'))+'</div>';
 if(p==='movies'&&!q&&s.movies.length){
  if(s.homeBusy)markup+='<div class="center" role="status">'+loadIcon()+' '+t('Загружаем ещё фильмы…','Loading more movies…')+'</div>';
  else if(s.homeError)markup+='<div class="center">'+t('Не удалось загрузить фильмы','Could not load more movies')+' '+btn('more-home','refresh-cw',t('Повторить','Retry'))+'</div>';
  else if(s.homeMore)markup+='<div class="center">'+btn('more-home','plus',t('Показать ещё','Load more'))+'</div>';
 }
 area.innerHTML=(inProfile?profilePanel():'')+markup;
 fetchVisible();
}
function task(j){
 const m=j.m,pause=j.status==='paused',ver=j.stage==='verifying',pct=Math.min(100,j.done*100/j.size);
 const retry=j.stage==='retry'?t('Источник не отвечает. Повтор через ','Source unavailable. Retrying in ')+clock(Math.max(0,Math.ceil(j.retryAt-Date.now()/1000))):'';
 return `<article class="task" data-id="${esc(j.id)}">${cover(m)}
 <div class="about">${title(m)}<div class="line"><span>${esc(resolutionLabel(j.label))} · ${bytes(j.done)} ${t('из','of')} ${bytes(j.size)}</span><div class="spacer"></div><strong>${pct.toLocaleString(lang(),{minimumFractionDigits:1,maximumFractionDigits:1})}%</strong></div>
 <div class="bar ${pause?'pause':''}"><i style="width:${pct}%"></i></div>
 <div class="sub">${j.error?`<span class="danger">${tr(j.error)}</span>`:pause?t('Приостановлено','Paused'):retry|| (j.rate?`<b>${bytes(j.rate)}${t('/с','/s')}</b> · ${t('Осталось','Remaining')} ${clock((j.size-j.done)/j.rate)}`:tr(j.stage))}</div></div>
 <div class="actions">${ver?loadIcon():(j.error?btn('variants','list','','square',t('Другие варианты загрузки','Other download options')):'')+btn(pause?'resume':'pause',pause?'play':'pause','','square',pause?t('Продолжить','Resume'):t('Пауза','Pause'))+btn('cancel','x','','square danger',t('Отменить загрузку','Cancel download'))}</div></article>`;
}
const choices=()=>({
 genre:['','adventure','animation','action','crime','drama','comedy','classic','romance','horror','fantasy','scifi','thriller','doc','history','family','western','war'].map(v=>[v,tr(v||'genre')]),
 year:[['',tr('year')],...Array.from({length:14},(_,i)=>{const v=String(2020-10*i)+t('-е','s');return [v,v]})],
 sort:['default','az','new','old'].map(v=>[v,tr(v)]),
 lang:[['ru','Русский'],['en','English']],
 theme:[['light',t('Светлая','Light')],['dark',t('Тёмная','Dark')],['chalk',t('Меловая доска','Chalkboard')],['gradient',t('Градиент','Gradient')]],
 scale:[80,90,100,110,120,125,130,140,150].map(v=>[v,v+' %'])
});
function settings(){
 const c=s.conf,opts=choices();
 const pick=k=>chip(k,'',(opts[k].find(o=>o[0]===(k==='theme'?appearanceTheme():c[k]))||opts[k][0])[1]);
 const field=(i,h,d,ctrl)=>`<div class="setting">${icon(i,20)}<div><h3>${h}</h3>${d?'<p>'+esc(d)+'</p>':''}</div>${ctrl}</div>`;
 return `<h2 class="sectionTitle">${t('Интерфейс','Appearance')}</h2>
 ${field('languages',t('Язык приложения','Language'),'',pick('lang'))}
 ${field('palette',t('Тема','Theme'),'',pick('theme'))}
 ${appearanceTheme()==='gradient'?field('palette',t('Цвета градиента','Gradient colors'),'',gradientControls()):''}
 ${field('monitor',t('Масштаб интерфейса','Interface scale'),'',pick('scale'))}
 ${field('monitor',t('Анимации','Animations'),'',`<button role="switch" aria-label="${t('Анимации','Animations')}" aria-checked="${c.animations}" class="toggle ${c.animations?'on':''}" data-a="animations"><i></i></button>`)}
 <h2 class="sectionTitle" style="margin-top:33px">${t('Загрузки','Downloads')}</h2>
 ${field('folder',t('Папка для новых фильмов','Location for new movies'),c.folder,btn('folderOpen','folder-open','','square',t('Открыть папку','Open folder'))+btn('folder','',t('Изменить','Change')))}
 ${field('bell',t('Уведомления о завершении загрузки','Completion notifications'),t('Показывать уведомление, когда фильм готов к просмотру.','Show a notification when a movie is ready to watch.'),`<button role="switch" aria-label="${t('Уведомления','Notifications')}" aria-checked="${c.notify}" class="toggle ${c.notify?'on':''}" data-a="notify"><i></i></button>`)}
 ${field('download',t('Продолжать загрузки после закрытия окна','Keep downloading after closing the window'),t('Во время загрузок WWI будет доступен через значок рядом с часами.','WWI stays in the notification area while downloads are running.'),`<button role="switch" aria-label="${t('Фоновая загрузка','Background downloads')}" aria-checked="${c.background}" class="toggle ${c.background?'on':''}" data-a="background"><i></i></button>`)}
 <div class="note"><b>WWI · Watch without interruptions</b><br>${t('WWI сверяет каталог с доступными раздачами. Языки издания проверяются после загрузки. Лайки хранятся в профиле на этом компьютере.','WWI checks available releases. Track information is verified after download. Favorites are saved to your profile on this computer.')}</div>`;
}
function gradientControls(){
 const color=(key,label)=>`<label class="gradient-color"><span>${label}</span><input type="color" data-color="${key}" value="${esc(s.conf[key])}"></label>`;
 return `<div class="gradient-controls"><div class="gradient-preview" aria-hidden="true"></div>${color('gradient_start',t('Начало','Start'))}${color('gradient_end',t('Конец','End'))}</div>`;
}
el('scroll').addEventListener('input',e=>{
 const key=e.target.dataset.color;
 if(!key)return;
 s.conf[key]=e.target.value;
 theme();
});
el('scroll').addEventListener('change',async e=>{
 const key=e.target.dataset.color;
 if(!key)return;
 const conf=await api.config(key,e.target.value);
 if(e.target.value===conf[key])s.conf[key]=conf[key];
});
function closeMenu(){el('menu').hidden=true}
function menu(anchor,key){
 const box=el('menu'),list=choices()[key],current=key==='theme'?appearanceTheme():(s.conf[key]??s[key]);
 if(!box.hidden&&box.dataset.key===key){closeMenu();return}
 box.dataset.key=key;
 box.innerHTML=list.map(([v,label],i)=>`<button data-a="pick" data-i="${i}" class="${current===v?'current':''}">${esc(label)}${current===v?icon('check',16):''}</button>`).join('');
 const r=anchor.getBoundingClientRect();
 box.hidden=false;
 box.style.left=Math.min(r.left,innerWidth-box.offsetWidth-12)+'px';
 box.style.top=(r.bottom+box.offsetHeight+12>innerHeight?Math.max(8,r.top-box.offsetHeight-6):r.bottom+6)+'px';
 box.scrollTop=0;box.querySelector('.current')?.scrollIntoView({block:'nearest'});
 menuCb=async i=>{
  const v=list[i][0];
  if(key in s.conf)await config(key,v);
  else{s[key]=v;tools();content();el('scroll').scrollTop=0}
 };
}
function dialog(h,body){
 const box=el('modal');
 box.classList.toggle('compact',innerHeight*100/s.conf.scale<665);
 box.innerHTML='<div class="modalHead"><h2>'+esc(h)+'</h2>'+btn('close','x','','icon',t('Закрыть','Close'))+'</div>'+body;
 if(!box.open)box.showModal();
 box.scrollTop=0;
}
function confirmOp(id,a){
 const cancel=a==='cancel';
 const library=a==='delete-library';
 const action=cancel?t('Отменить загрузку','Cancel download'):library?
  t('Удалить из библиотеки','Remove from library'):t('Удалить с устройства','Delete from device');
 const item=lib(id);
 const body=cancel?t('Загруженные части файла будут удалены.','Downloaded parts of this file will be deleted.'):
  item?.exists?(library?t('Файл будет удалён с устройства, а фильм исчезнет из библиотеки.','The file will be deleted and the movie removed from the library.'):
  t('Файл будет удалён с устройства. Карточка фильма останется в библиотеке.','The file will be deleted. The movie stays in the library.')):
  t('Фильм исчезнет из библиотеки.','The movie will be removed from the library.');
 dialog(action+'?',`<p class="muted">${esc(displayName(movie(id)))}<br>${esc(body)}</p><div class="dialogActions" data-id="${esc(id)}">${btn('close','',t('Назад','Back'))}${btn('yes-'+a,'',action,'btn danger')}</div>`);
}
function libraryMenu(card,x,y){
 const item=lib(card.dataset.id);
 if(!item)return;
 const box=el('menu');
 box.dataset.key='library-context';
 box.innerHTML=`<div data-id="${esc(item.id)}">${btn('delete-library','library-big',t('Удалить из библиотеки','Remove from library'),'menu-item danger')}
  ${btn('delete-device','hard-drive',t('Удалить с устройства','Delete from device'),'menu-item danger','',item.exists?'':'disabled')}</div>`;
 box.hidden=false;
 box.style.left=Math.max(8,Math.min(x,innerWidth-box.offsetWidth-8))+'px';
 box.style.top=Math.max(8,Math.min(y,innerHeight-box.offsetHeight-8))+'px';
 box.querySelector('button').focus();
}
let modalTicket=0;
function copyDetail(m,source=false){
 return `<div class="detail">${cover(m)}<div class="about">${title(m)}${info(m)}<div class="trusted">${icon(source?'shield-check':'film',16)}${source?`<button class="sourceLink" data-a="source" title="${t('Страница фильма','Movie page')}">${esc(m.source)} ${icon('external-link',13)}</button> · BitTorrent`:esc(m.source)}</div></div></div>`;
}
const LANG_MODES=['ru','subs','original'];
let optionMovie,downloadLanguage='original',releaseIntent='download';
const releaseHeading=()=>releaseIntent==='watch'?t('Издание для просмотра','Choose a release to watch'):t('Издание для скачивания','Choose a release to download');
function modeLabel(mode){
 return {ru:t('На русском','Russian audio'),subs:t('Оригинал с русскими субтитрами','Original with Russian subtitles'),original:t('В оригинале','Original audio')}[mode];
}
function installedVersion(option){
 return s.library.some(b=>b.exists&&(b.mode||'original')===downloadLanguage&&
  (b.token===option.token||option.seeders==null&&b.size===option.size&&b.id===dialogId));
}
function dubbingLabel(kind){
 return ({official:t('Заявлен официальный дубляж','Listed as official dubbing'),dub:t('Заявлен дубляж','Listed as dubbed'),
  mixed:t('Заявлены дубляж и закадровая озвучка','Lists dubbed and voice-over tracks'),
  voiceover:t('Закадровая озвучка','Voice-over'),unofficial:t('Неофициальная озвучка','Unofficial audio')})[kind]||
  t('Тип озвучки не указан','Dubbing type not listed');
}
function bestRelease(available,mode,watching){
 let candidates=available;
 if(mode==='ru'){
  for(const kind of ['official','dub']){
   const matches=available.filter(({row})=>row.dubbing===kind&&!row.hardSubs);
   if(matches.length){candidates=matches;break}
  }
 }
 if(watching){
  candidates=[...candidates].sort((a,b)=>a.row.size-b.row.size||(b.row.seeders??0)-(a.row.seeders??0));
 }
 return candidates[0]?.index??-1;
}
function drawOptions(){
 const current=optionMovie,mode=downloadLanguage;
 const watching=releaseIntent==='watch';
 const supported=versions.map((row,index)=>({row,index})).filter(({row})=>row[mode]);
 const selecting=!supported.some(({row,index})=>index===selected&&!installedVersion(row));
 if(selecting)selected=bestRelease(supported.filter(({row})=>!installedVersion(row)),mode,watching);
 const list=supported.map(({row:o,index:i})=>{
  const present=installedVersion(o);
  const title=o.width&&o.height?o.width+' × '+o.height:resolutionLabel(o.label);
  const rate=o.duration&&o.seeders==null?(8*o.size/o.duration/1e6).toLocaleString(lang(),{maximumFractionDigits:2})+t(' Мбит/с',' Mbps'):'';
  const facts=[o.provider,o.seeders!=null?t('Сиды ','Seeds ')+o.seeders:'',o.hdr?'HDR':'',o.release?null:rate].filter(Boolean).join(' · ');
  const labels=[mode==='ru'&&dubbingLabel(o.dubbing),o.hardSubs&&t('Вшитые субтитры','Burned-in subtitles')].filter(Boolean);
  return `<button data-a="quality" data-i="${i}" class="option ${i===selected?'on':''}" title="${esc([o.edition,o.release||o.name].filter(Boolean).join(' / '))}" ${present?'disabled':''}>
  <span class="radio"></span><strong class="${o.label==='Video'?'resolution-unknown':''}">${esc(title)}</strong><span class="option-text"><span>${esc(facts)}</span>
  <span class="name">${esc(present?t('В библиотеке','In library'):o.release||o.name)}</span>${labels.length?`<span class="release-tags">${esc(labels.join(' · '))}</span>`:''}</span><span class="option-size">${bytes(o.size)}</span></button>`
 }).join('');
 const start=btn(watching?'watch-now':'start',watching?'play':'download',watching?t('Начать просмотр','Start watching'):t('Начать скачивание','Start download'),'btn primary','',selected<0?'disabled':'');
 const picked=versions[selected];
 const modes=LANG_MODES.map(m=>btn('audioMode','',modeLabel(m),'chip '+(mode===m?'chosen':''),'',
    'data-mode="'+m+'" aria-pressed="'+(mode===m)+'"')).join('');
 const none=t('Пока нет изданий для этого варианта языка. Выбери другой вариант.','No releases for this language option. Choose another option.');
 const source=picked?.seeders==null?copyDetail(current,true):copyDetail({...current,source:picked.provider+' · BitTorrent'});
 const details=[];
 if(mode==='ru'&&list)details.push(t('Пометки об озвучке взяты из описания раздачи.','Audio labels come from the release description.'));
 if(mode==='ru'&&['voiceover','mixed','unofficial'].includes(picked?.dubbing))details.push(t('Оригинальные голоса могут быть слышны вместе с переводом.','Original voices may still be audible under the translation.'));
 if(picked?.hardSubs)details.push(t('Вшитые субтитры указаны в описании раздачи. Их нельзя отключить.','The release lists burned-in subtitles. They cannot be switched off.'));
 dialog(releaseHeading(),source+`<div class="label">${t('Язык просмотра','Playback language')}</div>
 <div class="language-tabs">${modes}</div>
 <div class="options">${list||'<p class="muted language-empty">'+none+'</p>'}</div>
 ${details.length?`<p class="release-note muted">${esc(details.join(' '))}</p>`:''}
 ${watching?'':`<div class="path" title="${esc(s.conf.folder)}">${icon('folder',16)}<span class="trunc">${esc(s.conf.folder)}</span></div>`}
 <div class="dialogActions">${btn('close','',t('Закрыть','Close'))}${start}</div>`);
 if(selecting){
  const options=el('modal').querySelector('.options');
  const chosen=options.querySelector('.option.on');
  if(chosen)options.scrollTop=chosen.getBoundingClientRect().top-options.getBoundingClientRect().top;
 }
}
async function variants(id,intent='download'){
 const m=movie(id);if(!m)return;
 const ticket=++modalTicket;
 selected=-1;versions=[];dialogId=id;releaseIntent=intent;
 const h=releaseHeading();
 dialog(h,copyDetail(m)+'<div class="center">'+loadIcon()+' '+t('Ищем подходящий фильм...','Searching for a matching film...')+'</div>');
 const res=await api.options(id);
 if(!el('modal').open||ticket!==modalTicket)return;
 if(res.movie&&res.movie.id===m.id)Object.assign(m,res.movie);
 optionMovie=m;
 versions=res.items||[];
 if(!versions.length){
  const missing=res.error==='missing';
  dialog(h,copyDetail(m)+`<div class="note">${missing?t('Сейчас нет подходящей раздачи с отдельным фильмом.','No individual release is available right now.'):t('Источники не ответили. Повтори проверку через некоторое время.','Sources did not respond. Try again shortly.')}</div><div class="dialogActions">${btn('close','',t('Закрыть','Close'))}${btn('retry','refresh-cw',t('Проверить снова','Check again'))}</div>`);
  return;
 }
 const first=lang()==='ru'?LANG_MODES:[...LANG_MODES].reverse();
 downloadLanguage=first.find(m=>versions.some(v=>v[m]))||'original';
 drawOptions();
}
async function config(k,v){s.conf=await api.config(k,v);draw()}
async function click(a,id,node){
 if(['movies','library','profile','settings','paused','active'].includes(a))return go(a);
 if(a in choices())return menu(node,a);
 if(a==='profile-folder'){
  s.profileFolder=s.profileFolder===node.dataset.folder?'':node.dataset.folder;
  s.query='';header();content();return;
 }
 if(a==='rate'){openRating(id);return}
 if(a==='profile-edit'){
  dialog(t('Редактирование профиля','Edit profile'),`<div class="profile-edit-avatar">${avatar()}${btn('avatar-change','user-round',t('Изменить аватарку','Change avatar'))}</div>
  <div id="avatarDrop" class="avatar-drop" hidden>${icon('image-off',24)}<span>${t('Перетащи изображение сюда','Drop an image here')}</span>${btn('avatar-file','folder-open',t('Выбрать файл','Choose a file'))}<small>${t('PNG, JPEG или WebP · до 6 МБ','PNG, JPEG or WebP · up to 6 MB')}</small><small id="avatarError" class="danger" role="alert" hidden></small></div>
  <label class="profile-edit-label" for="nick">${t('Ник','Nickname')}</label>
  <input id="nick" maxlength="32" placeholder="${t('Гость','Guest')}" value="${esc(s.profile.nick||'')}">
  <label class="profile-edit-label" for="bio">${t('Цитата','Quote')}</label>
  <textarea id="bio" maxlength="160" placeholder="${t('Место для вашей цитаты','A place for your quote')}">${esc(s.profile.bio)}</textarea>
  <div class="dialogActions">${btn('close','',t('Отмена','Cancel'))}${btn('profile-save','check',t('Сохранить','Save'),'btn primary')}</div>`);
  return;
 }
 if(a==='avatar-change'){
  el('avatarDrop').hidden=false;
  el('avatarDrop').querySelector('button').focus();return;
 }
 if(a==='avatar-file'){applyAvatar(await api.avatar());return}
 if(a==='profile-save'){
  merge(await api.bio(el('bio').value,el('nick').value));el('modal').close();nav();header();content();return;
 }
 if(a==='top'){
  if(s.profile.top.length>=10&&!s.profile.top.includes(filmKey(id))){
   dialog(t('Список любимых фильмов заполнен!','Your top ten is full!'),`<p class="muted">${t('Чтобы добавить в список новый фильм, сначала удалите старый','Remove a movie before adding another one')}</p><div class="dialogActions">${btn('close','',t('Закрыть','Close'))}</div>`);
   return;
  }
  merge(await api.action(id,'top'));content();return;
 }
 if(a==='pick'){closeMenu();return menuCb(Number(node.dataset.i))}
 if(a==='clear'||a==='reset'){
  if(a==='reset')return go(s.page);
  el('find').value='';query('');el('find').focus();return
 }
 if(a==='grid'||a==='list')return config('view',a);
 if(a==='more')return search(serial,s.more?s.next:1);
 if(a==='retry-home'||a==='more-home')return refreshHome();
 if(a==='close'){el('modal').close();return}
 if(a==='open'||a==='play'){
  if(lib(id)?.exists)return openPlayer(id);
  if(lib(id)?.online&&!job(id))return variants(id,'watch');
  if(job(id))return go(job(id).status);
  if(s.page==='library')return toast(t('Файл больше не доступен','File unavailable'));
  return variants(id,'watch')
 }
 if(a==='watch-options')return variants(id,'watch');
 if(a==='variants')return variants(id||dialogId);
 if(a==='retry')return variants(dialogId,releaseIntent);
 if(a==='wiki'||a==='licence')return api.reference(id||dialogId,a==='licence');
 if(a==='source')return api.source(dialogId,versions[selected]?.token||'');
 if(a==='audioMode'){downloadLanguage=node.dataset.mode;selected=-1;drawOptions();return}
 if(a==='quality'){
  selected=Number(node.dataset.i);
  const list=el('modal').querySelector('.options');
  const top=list.scrollTop;
  drawOptions();
  el('modal').querySelector('.options').scrollTop=top;
  return
 }
 if(a==='start'||a==='watch-now'){
  const option=versions[selected];
  if(!option)return;
  node.disabled=true;
  if(a==='watch-now'&&!(await api.media_ready())){
   node.querySelector('span').textContent=t('Загружаем компоненты плеера…','Downloading playback components…');
  }
  const response=a==='watch-now'?await api.watch(dialogId,option.token,downloadLanguage):
   {status:await api.enqueue(dialogId,option.token,downloadLanguage)};
  el('modal').close();
  if(response.token)return openPlayer(response.id,response);
  if(response.status==='installed'&&response.id){await go('library');return openPlayer(response.id)}
  if(response.status==='ok'){await go('active');return}
  toast(tr(response.status));return
 }
 if(['cancel','delete-library','delete-device'].includes(a)){
  closeMenu();return confirmOp(id,a);
 }
 if(a==='yes-delete-library'||a==='yes-delete-device'){
  node.disabled=true;
  const result=await api.remove_movie(id,a==='yes-delete-library'?'library':'device');
  el('modal').close();
  if(result.state)merge(result.state);
  nav();tools();content();
  if(!result.ok)toast(t('Не удалось удалить файл','Could not delete the file'));
  return;
 }
 if(a==='all'){
  const op=s.page==='active'?'pause':'resume';
  for(const j of s.jobs.filter(j=>j.status===s.page&&j.stage!=='verifying'))merge(await api.action(j.id,op));
  draw();return
 }
 if(['pause','resume','favorite','watchlist','yes-cancel'].includes(a)){
  const added=a==='favorite'&&!fav(id);
  el('modal').close();merge(await api.action(id,a.replace('yes-','')));nav();tools();content();
  if(added&&s.page!=='profile')toast(t('Добавлено в избранное','Added to favorites'),'profile',tr('profile'));
  return
 }
 if(a==='folderOpen'){await api.show_folder(id||'');return}
 if(a==='folder'||a==='local'){merge(await api[a]());draw();return}
 if(a==='notify')return config('notify',!s.conf.notify);
 if(a==='background')return config('background',!s.conf.background);
 if(a==='animations')return config('animations',!s.conf.animations);
}
function applyAvatar(result){
 const error=el('avatarError');
 if(error)error.hidden=true;
 if(result?.state){
  merge(result.state);nav();content();
  el('modal').querySelector('.profile-edit-avatar .avatar')?.remove();
  el('modal').querySelector('.profile-edit-avatar')?.insertAdjacentHTML('afterbegin',avatar());
 }else if(result?.error&&error){
  error.textContent=t('Выбери одно изображение до 6 МБ в указанном формате.','Choose one image under 6 MB in a supported format.');
  error.hidden=false;
 }
}
document.addEventListener('dragover',e=>{
 e.preventDefault();
 const zone=e.target.closest('#avatarDrop');
 if(zone&&!zone.hidden&&e.dataTransfer.types.includes('Files')){
  zone.classList.add('dragging');e.dataTransfer.dropEffect='copy';
 }else e.dataTransfer.dropEffect='none';
});
document.addEventListener('dragleave',e=>{
 const zone=e.target.closest('#avatarDrop');
 if(zone&&!zone.contains(e.relatedTarget))zone.classList.remove('dragging');
});
document.addEventListener('drop',async e=>{
 e.preventDefault();
 const zone=e.target.closest('#avatarDrop');
 if(!zone||zone.hidden)return;
 zone.classList.remove('dragging');
 const [file]=e.dataTransfer.files;
 if(e.dataTransfer.files.length!==1||file.size>6*1024**2){applyAvatar({error:'image'});return}
 const reader=new FileReader();
 reader.onload=async()=>applyAvatar(await api.drop_avatar(String(reader.result).split(',')[1]));
 reader.onerror=()=>applyAvatar({error:'image'});
 reader.readAsDataURL(file);
});
el('content').addEventListener('contextmenu',e=>{
 const card=e.target.closest('article[data-id]');
 if(s.page!=='library'||!card||!lib(card.dataset.id))return;
 e.preventDefault();
 const bounds=card.getBoundingClientRect();
 libraryMenu(card,e.clientX||bounds.left,e.clientY||bounds.top);
});
document.addEventListener('click',e=>{
 const target=e.target.closest('[data-a]');
 if(!e.target.closest('#menu')&&!target?.classList.contains('chip'))closeMenu();
 if(!target){if(e.target===el('modal')){const r=e.target.getBoundingClientRect();if(e.clientX<r.x||e.clientX>r.right||e.clientY<r.y||e.clientY>r.bottom)e.target.close()}return}
 if(!target.closest('#menu')&&!(target.dataset.a in choices()))closeMenu();
 const id=target.closest('[data-id]')?.dataset.id;
 click(target.dataset.a,id,target).catch(err=>{console.error(err);toast(t('Операция не выполнена','Unable to complete operation'))});
});
window.addEventListener('resize',()=>{closeMenu();el('modal').classList.toggle('compact',innerHeight*100/s.conf.scale<665)});el('scroll').addEventListener('scroll',closeMenu);
document.addEventListener('keydown',e=>{
 if(!el('player').hidden||el('modal').open)return;
 if(e.key==='Escape'){if(!el('menu').hidden)closeMenu();else if(s.query)click('clear');return}
 if(e.ctrlKey&&e.code==='KeyK'){e.preventDefault();if(el('find')){el('find').focus();el('find').select()}else go('movies').then(()=>el('find').focus())}
 if((e.key==='Enter'||e.code==='Space')&&e.target.matches('article[data-a]')){e.preventDefault();e.target.click()}
 if(e.key==='Enter'&&e.target.id==='find'&&s.loading&&searchTimer){clearTimeout(searchTimer);searchTimer=null;search(++serial,1)}
});
async function poll(){
 if(polling||!api)return;
 polling=true;
 try{
  const prev=s.jobs.map(x=>x.id+x.status).join(',');
  const d=await api.state(false);merge(d);
  const changed=prev!==s.jobs.map(x=>x.id+x.status).join(',')||d.events.length>0;
  if(changed){nav();tools();content()}
  else if(['active','paused'].includes(s.page)){
   $$('.task').forEach(node=>{
    const j=job(node.dataset.id);if(!j)return;
    const t=document.createElement('template');t.innerHTML=task(j);
    node.querySelector('.about').innerHTML=t.content.querySelector('.about').innerHTML;
    if(j.stage==='verifying')node.querySelector('.actions').innerHTML=loadIcon();
   })
  }
 }finally{polling=false}
}
async function refreshHome(){
 if(s.homeBusy)return;
 s.homeBusy=true;s.homeError=false;
 if(s.page==='movies'&&!norm(s.query))content();
 try{
  const result=await api.discover(s.movies.length);
  s.homeError=!!result.error;
  if(result.movies){s.movies=result.movies;s.homeMore=result.more}
 }catch(_error){s.homeError=true}
 finally{
  s.homeBusy=false;
  if(s.page==='movies'&&!norm(s.query))content();
 }
}
window.addEventListener('pywebviewready',async()=>{
 api=window.pywebview.api;
 merge(await api.state(true));
 draw();window.wwcReady=true;
 refreshHome();
 setInterval(poll,750);
});

