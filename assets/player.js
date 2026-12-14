'use strict';
const player=el('player'),video=el('video');
let current=null,playingMovie=null,full=false,changingWindow=false,closingPlayer=false,ended=false,marked=false;
let endTimer;
let volumeTimer,autohide,flashTimeout,clickTimeout,lastPos=0,scrubbing=false,positionWrites=Promise.resolve();
const pc=(id,ic,title,body='')=>`<button id="${id}" title="${esc(title)}" aria-label="${esc(title)}">${ic?icon(ic,23):''}${body}</button>`;
function wake(){
 player.classList.remove('idle');
 clearTimeout(autohide);
 if(!video.paused&&!scrubbing&&!ended)autohide=setTimeout(()=>{if(!video.paused&&!scrubbing&&!ended)player.classList.add('idle')},2600);
}
function blink(mark){
 el('flash').innerHTML=mark;
 el('flash').hidden=false;
 clearTimeout(flashTimeout);
 flashTimeout=setTimeout(()=>el('flash').hidden=true,630);
}
async function windowMode(wanted=!full,compact=false){
 if(changingWindow)return;
 changingWindow=true;
 try{
  if(compact){await api.compact();full=false}
  else full=await api.fullscreen(wanted);
  player.classList.toggle('mini-player',compact);
  const control=el('full');
  if(control){
   control.innerHTML=icon(compact?'maximize':'picture-in-picture-2',23);
   control.title=compact?t('На весь экран (F)','Fullscreen (F)'):t('Картинка в картинке (F)','Picture-in-picture (F)');
   control.setAttribute('aria-label',control.title);
  }
  wake();
 }finally{changingWindow=false}
}
async function togglePip(){
 if(!current||changingWindow||closingPlayer||ended)return;
 if(player.classList.contains('mini-player'))return restorePip();
 await windowMode(false,true);
}
async function restorePip(){
 if(current&&!closingPlayer&&player.classList.contains('mini-player'))await windowMode(true);
}
function playPause(){
 if(!current||ended)return;
 if(video.paused)video.play().catch(()=>{});else video.pause();
 blink(icon(video.paused?'pause':'play',29,true));wake();
}
function skip(n){
 if(!playDuration()||ended)return;
 seekTo(playTime()+n);
 blink(icon(n<0?'rotate-ccw':'rotate-cw',22)+(n<0?'−5':'+5')+t(' с',' s'));wake();
}
function playDuration(){
 return livePreview?livePreview.total:Number.isFinite(video.duration)?video.duration:0;
}
function playTime(){
 return livePreview?.pending?livePreview.start:video.currentTime||0;
}
function seekTo(seconds){
 const total=playDuration();
 if(!total||ended)return;
 const target=Math.max(0,Math.min(total-.05,seconds));
 if(livePreview&&!bufferedAt(target)){
  switchStream(target,livePreview.pending?livePreview.autoplay:!video.paused);
 }else video.currentTime=target;
 syncTime();
}
function syncPlay(){
 if(!current)return;
 el('togglePlay').innerHTML=icon(video.paused?'play':'pause',22,true);
 el('togglePlay').title=video.paused?t('Смотреть (пробел)','Play (space)'):t('Пауза (пробел)','Pause (space)');
 wake();
}
function changeVolume(level,mute=false){
 if(!current)return;
 const n=Math.max(0,Math.min(100,Math.round(level)));
 video.volume=n/100;video.muted=Boolean(mute);
 s.conf.volume=n;s.conf.muted=video.muted;
 syncVol();wake();
 clearTimeout(volumeTimer);
 volumeTimer=setTimeout(saveVolume,180);
}
async function saveVolume(){
 clearTimeout(volumeTimer);
 await Promise.all([api.config('volume',s.conf.volume),api.config('muted',s.conf.muted)]);
}
function nudge(delta){
 changeVolume((video.muted?0:video.volume*100)+delta);
 blink(icon(video.volume===0?'volume-x':'volume-2',21)+Math.round(video.volume*100)+'%');
}
function syncVol(){
 if(!current)return;
 const v=video.muted?0:video.volume;
 el('percent').textContent=Math.round(v*100)+'%';el('volume').title=el('percent').textContent;el('volume').value=v;el('volume').style.setProperty('--fill',v*100+'%');
 el('mute').innerHTML=icon(v===0?'volume-x':v<.5?'volume-1':'volume-2',23);
}
async function remember(finished=false){
 if(!current||(!finished&&(ended||livePreview?.pending)))return;
 const total=playDuration();
 if(!total)return;
 const sec=finished?0:Math.min(total,playTime());
 lastPos=performance.now();
 const item=lib(current);
 if(item)item.position=[sec,total];
 const id=current;
 positionWrites=positionWrites.catch(()=>{}).then(()=>api.position(id,sec,total,finished));
 return positionWrites;
}
function syncTime(){
 if(!current)return;
 const p=playTime(),total=playDuration(),range=previewBounds();
 const r=el('seek');
 r.max=total||1;r.disabled=!total;
 if(!scrubbing)r.value=p;
 r.style.setProperty('--fill',Math.min(100,p/(total||1)*100)+'%');
 r.style.setProperty('--buffer-start',Math.min(100,(range?.[0]||0)/(total||1)*100)+'%');
 r.style.setProperty('--buffer-end',Math.min(100,(range?.[1]||0)/(total||1)*100)+'%');
 r.title=clock(Number(r.value));
 el('time').textContent=clock(p)+(total?' / '+clock(total):'');
 if(performance.now()-lastPos>4800&&!video.paused&&!scrubbing)remember();
}
async function openPlayer(id,preview=null){
 if(current){if(preview?.token)api.stop_preview(preview.token);return}
 const token=preview?.token;
 const b=token?{m:preview.movie,captions:preview.mode==='subs',position:preview.position}:lib(id);
 if(!b||(!token&&!b.exists))return;
 current=id;playingMovie=b.m;ended=false;marked=false;lastPos=performance.now();scrubbing=false;
 el('watchEnd').hidden=true;
 el('playerHead').innerHTML=pc('back','arrow-left',t('Назад (Esc)','Back (Esc)'))+'<span class="trunc">'+esc(displayName(b.m))+'</span>';
 const jump=(k,ic,name)=>`<button class="skip" id="${k}" title="${name}" aria-label="${name}">${icon(ic,25)}<b>5</b></button>`;
 el('controls').innerHTML=`<input type="range" id="seek" min="0" max="1" value="0" step=".05" aria-label="${t('Позиция','Seek')}">
 <div class="line">${pc('togglePlay','play',tr('play'))}
 ${jump('skipminus','rotate-ccw',t('Назад на 5 секунд (←)','Back 5 seconds (←)'))}${jump('skipplus','rotate-cw',t('Вперёд на 5 секунд (→)','Forward 5 seconds (→)'))}
 ${pc('mute','volume-2',t('Звук (M)','Mute (M)'))}<input type="range" id="volume" min="0" max="1" value="1" step=".01" aria-label="${t('Громкость','Volume')}">
 <span id="percent"></span><span id="time">0:00 / 0:00</span><div class="spacer"></div>
 ${b.captions?pc('cc','captions',t('Русские субтитры (C)','Russian subtitles (C)')):''}${pc('speed','',t('Скорость воспроизведения','Playback speed'),'1×')}${pc('full','picture-in-picture-2',t('Картинка в картинке (F)','Picture-in-picture (F)'))}</div>`;
 el('playError').hidden=true;el('flash').hidden=true;player.hidden=false;player.focus();
 el('back').onclick=()=>closePlayer();el('togglePlay').onclick=playPause;
 el('skipminus').onclick=()=>skip(-5);el('skipplus').onclick=()=>skip(5);
 el('full').onclick=togglePip;
 el('mute').onclick=()=>changeVolume(video.volume?video.volume*100:50,video.volume>0&&!video.muted);
 el('speed').onclick=()=>{
  const speeds=[.5,.75,1,1.25,1.5,1.75,2];
  video.playbackRate=speeds[(speeds.indexOf(video.playbackRate)+1)%speeds.length];
  el('speed').textContent=video.playbackRate+'×';wake();
 };
 el('volume').oninput=e=>changeVolume(Number(e.target.value)*100);
 el('seek').onpointerdown=()=>{scrubbing=true;wake()};
 el('seek').oninput=e=>{e.target.title=clock(Number(e.target.value))};
 el('seek').onchange=e=>{scrubbing=false;seekTo(Number(e.target.value));wake()};
 video.onloadedmetadata=()=>{
  if(current!==id)return;
  if(!token&&b.position[0]>0&&b.position[0]<video.duration-1.5)video.currentTime=b.position[0];
  syncTime();
 };
 video.volume=(s.conf.volume??100)/100;video.muted=!!s.conf.muted;
 video.replaceChildren();
 if(b.captions){
  const cc=el('cc'),track=document.createElement('track');
  track.kind='subtitles';
  track.srclang='ru';
  track.label=t('Русские субтитры','Russian subtitles');
  if(!token)track.src='captions/'+encodeURIComponent(id);
  track.default=true;
  video.append(track);
  track.track.mode='showing';
  cc.setAttribute('aria-pressed','true');
  cc.onclick=()=>{
   track.track.mode=cc.getAttribute('aria-pressed')==='true'?'hidden':'showing';
   cc.setAttribute('aria-pressed',String(track.track.mode==='showing'));
  };
 }
 video.playbackRate=1;
 syncVol();syncPlay();syncTime();
 await windowMode(true);
 if(current!==id||closingPlayer)return;
 if(token){
  startStream(preview);
 }else{
  video.src='play/'+encodeURIComponent(id);
  video.play().catch(()=>syncPlay());
 }
}
async function closePlayer(home=false){
 if(!current||closingPlayer)return;
 closingPlayer=true;
 clearTimeout(clickTimeout);
 clearTimeout(endTimer);
 try{
  await remember();
  current=null;
  video.pause();
  stopStream();
  video.removeAttribute('src');video.replaceChildren();video.load();
  if(full)await windowMode(false);
  await api.playback(false);
  await saveVolume();
  if(home===true)await go('movies');
  else{merge(await api.state(true));nav();tools();content()}
 }finally{
  player.hidden=true;player.classList.remove('idle','mini-player');
  closingPlayer=false;
 }
}
function ratingButtons(){
 return `<div class="rating-choices" role="group" aria-label="${t('Оценка от 1 до 10','Rating from 1 to 10')}">${Array.from({length:10},(_,i)=>
  `<button type="button" class="score-choice" aria-pressed="false" data-score="${i+1}">${i+1}</button>`).join('')}</div>`;
}
function bindRating(root,m,id,onSave=()=>{}){
 let picked=ratingFor(m)||0,busy=false;
 const buttons=Array.from(root.querySelectorAll('[data-score]'));
 const paint=value=>buttons.forEach((button,i)=>{
  button.classList.toggle('filled',i<value);
  button.style.setProperty('--score-hue',String(i<4?i*14:56+(i-4)*12));
  button.style.setProperty('--hatch-interval',(8-i*.53)+'px');
  button.style.setProperty('--hatch-opacity',String(.30+i*.073));
  button.style.setProperty('--score-stop',i*100/9+'%');
  button.setAttribute('aria-pressed',String(i+1===picked));
 });
 paint(picked);
 buttons.forEach((button,i)=>{
  const preview=()=>{if(!picked&&!busy)paint(i+1)};
  button.onpointerenter=preview;
  button.onfocus=preview;
  button.onclick=async ()=>{
   if(busy)return;
   busy=true;
   try{
    merge(await api.rate(id,i+1));
    picked=ratingFor(m)||0;
    paint(picked);
    onSave();
   }finally{busy=false}
  };
 });
}
function openRating(id){
 const m=movie(id);if(!m)return;
 dialog(t('Твоя оценка','Your rating'),copyDetail(m)+ratingButtons()+
  `<div class="dialogActions">${btn('close','',t('Закрыть','Close'))}</div>`);
 bindRating(el('modal'),m,id,content);
}
function endPanel(){
 const panel=el('watchEnd');
 panel.innerHTML=`<section class="end-card">
  <h2>${esc(displayName(playingMovie))}</h2><p>${t('Твоя оценка','Your rating')}</p>
  ${ratingButtons()}
  <div class="end-actions">${pc('watchAgain','rotate-ccw',t('Смотреть заново','Watch again'),t('Смотреть заново','Watch again'))}
  ${pc('watchHome','clapperboard',t('На главную','Back to Movies'),t('На главную','Back to Movies'))}</div></section>`;
 panel.hidden=false;
 bindRating(panel,playingMovie,current);
 el('watchAgain').onclick=()=>{
  ended=false;panel.hidden=true;
  if(livePreview)switchStream(0,true);
  else{video.currentTime=0;video.play().catch(()=>{})}
 };
 el('watchHome').onclick=()=>closePlayer(true);
 el('watchAgain').focus();
}
video.onplaying=()=>{
 syncPlay();
 if(current&&livePreview?.online&&!marked){marked=true;api.viewed(current)}
};
video.onpause=()=>{syncPlay();if(current&&video.readyState>0&&!closingPlayer)remember()};
video.onprogress=syncTime;video.ontimeupdate=syncTime;video.ondurationchange=syncTime;video.onvolumechange=syncVol;
video.onended=async ()=>{
 if(!current||livePreview&&(livePreview.pending||livePreview.failed))return;
 ended=true;wake();
 const id=current;
 const saved=remember(true);
 clearTimeout(endTimer);
 endTimer=setTimeout(async()=>{
  await saved.catch(()=>{});
  if(current!==id||!ended||closingPlayer)return;
  await restorePip();
  if(current===id&&ended&&!closingPlayer)endPanel();
 },1000);
};
video.onerror=()=>{
 if(!current)return;
 el('playError').textContent=t('Не удалось воспроизвести видео. Проверьте файл и поддержку кодека в Windows.','Unable to play this file. Check the file and Windows codec support.');
 el('playError').hidden=false;wake();
};
video.onclick=()=>{clearTimeout(clickTimeout);clickTimeout=setTimeout(playPause,220)};
video.ondblclick=()=>{clearTimeout(clickTimeout);togglePip()};
player.onpointermove=wake;
player.addEventListener('wheel',e=>{if(!current||ended||!e.deltaY||e.ctrlKey)return;e.preventDefault();nudge(e.deltaY<0?5:-5)},{passive:false});
player.onpointerup=()=>{scrubbing=false;wake()};
document.addEventListener('keydown',e=>{
 if(!current)return;
 if(ended){if(e.code==='Escape')closePlayer();return}
 const actions={Space:playPause,KeyK:playPause,ArrowRight:()=>skip(5),ArrowLeft:()=>skip(-5),KeyF:togglePip,
  ArrowUp:()=>nudge(5),ArrowDown:()=>nudge(-5),KeyC:()=>el('cc')?.click(),KeyM:()=>el('mute').click(),
  Escape:()=>closePlayer()};
 if(actions[e.code]){
  e.preventDefault();e.stopPropagation();
  if(!e.repeat||e.code.startsWith('Arrow'))actions[e.code]();wake();
 }
});

