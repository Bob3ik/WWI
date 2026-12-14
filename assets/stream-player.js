'use strict';
let livePreview=null;

function mediaWait(target,event,signal){
 return new Promise((ok,fail)=>{
  function finish(success){
   target.removeEventListener(event,onEvent);
   target.removeEventListener('error',onError);
   signal.removeEventListener('abort',onError);
   success?ok():fail(new Error(signal.aborted?'closed':'stream error'));
  }
  const onEvent=()=>finish(true),onError=()=>finish(false);
  if(signal.aborted){onError();return}
  target.addEventListener(event,onEvent,{once:true});
  target.addEventListener('error',onError,{once:true});
  signal.addEventListener('abort',onError,{once:true});
 });
}

function resetStreamPart(preview){
 preview.abort?.abort();
 if(preview.url)URL.revokeObjectURL(preview.url);
}

function stopStream(){
 if(!livePreview)return;
 const preview=livePreview;
 livePreview=null;
 resetStreamPart(preview);
 api.stop_preview(preview.token);
}

function previewError(){
 if(!livePreview)return;
 livePreview.failed=true;
 el('playError').textContent=t('Поток прервался. Попробуй другую позицию или другую раздачу.','The stream stopped. Try another position or release.');
 el('playError').hidden=false;
 wake();
}

function previewBounds(){
 if(!livePreview||livePreview.pending||!video.buffered.length)return null;
 return [video.buffered.start(0),video.buffered.end(video.buffered.length-1)];
}

function bufferedAt(target){
 if(livePreview.pending||livePreview.failed)return false;
 return Array.from({length:video.buffered.length},(_,i)=>i).some(i=>
  target>=video.buffered.start(i)&&target<video.buffered.end(i)-.03);
}

function startStream(preview){
 const [position,known]=preview.position;
 livePreview={token:preview.token,online:preview.online,total:known||preview.movie.duration||0,part:0};
 return switchStream(position,true);
}

async function switchStream(seconds,autoplay){
 if(!livePreview)return;
 const preview=livePreview;
 resetStreamPart(preview);
 const media=new MediaSource(),abort=new AbortController();
 const signal=abort.signal,url=URL.createObjectURL(media);
 const speed=video.playbackRate;
 const start=seconds.toFixed(3),part=++preview.part;
 Object.assign(preview,{abort,url,start:seconds,autoplay,pending:true,failed:false});
 el('playError').textContent=seconds?t('Буферизация с '+clock(seconds)+'…','Buffering from '+clock(seconds)+'…'):
  t('Загружаем начало фильма…','Buffering the start of the movie…');
 el('playError').hidden=false;
 syncTime();
 const open=mediaWait(media,'sourceopen',signal);
 video.src=url;
 try{
  await open;
  const response=await fetch('stream/'+preview.token+'?start='+start+'&part='+part,{signal});
  if(!response.ok||!response.body)throw new Error('No stream');
  const duration=Number(response.headers.get('X-WWI-Duration'));
  if(duration>0&&Number.isFinite(duration))preview.total=duration;
  const offset=Number(response.headers.get('X-WWI-Start'))||0;
  preview.start=offset;
  const audio=response.headers.get('X-WWI-Audio')==='yes';
  const captions=response.headers.get('X-WWI-Captions'),track=video.querySelector('track')?.track;
  if(track){
   for(const cue of Array.from(track.cues||[]))track.removeCue(cue);
   el('cc').hidden=captions!=='text';
  }
  const mime='video/mp4; codecs="avc1.42C01F'+(audio?',mp4a.40.2':'')+'"';
  const buffer=media.addSourceBuffer(mime);
  buffer.timestampOffset=offset;
  if(preview.total)media.duration=preview.total;
  syncTime();
  const reader=response.body.getReader();
  let started=false;
  try{
   while(!signal.aborted){
    const bounds=previewBounds();
    if(bounds&&bounds[1]-video.currentTime>25){
     await new Promise(resolve=>setTimeout(resolve,300));
     continue;
    }
    const {value,done}=await reader.read();
    if(signal.aborted||done)break;
    if(bounds&&video.currentTime-bounds[0]>95){
     buffer.remove(bounds[0],video.currentTime-60);
     await mediaWait(buffer,'updateend',signal);
    }
    buffer.appendBuffer(value);
    await mediaWait(buffer,'updateend',signal);
    if(!started&&video.buffered.length){
     started=true;
     preview.pending=false;
     video.currentTime=Math.max(offset,video.buffered.start(0));
     video.playbackRate=speed;
     el('playError').hidden=true;
     if(autoplay)video.play().catch(()=>{});
     if(track&&captions==='text')streamCaptions(preview.token,track,signal,offset,part);
     syncTime();
    }
   }
   if(signal.aborted)return;
   if(!started)throw new Error('Empty movie');
   const lastTime=video.buffered.end(video.buffered.length-1);
   if(duration&&duration-lastTime>3)throw new Error('Incomplete movie');
   if(!duration)preview.total=lastTime;
   if(media.readyState==='open')media.endOfStream();
   syncTime();
  }finally{reader.releaseLock()}
 }catch(_error){
  if(!signal.aborted&&livePreview===preview)previewError();
 }
}

function timestamp(text){
 const parts=text.trim().replace(',','.').split(':').map(Number);
 return parts.reduce((total,x)=>total*60+x,0);
}

async function streamCaptions(token,track,signal,start,part){
 try{
  const result=await fetch('streamsub/'+token+'?start='+start.toFixed(3)+'&part='+part,{signal});
  if(!result.ok||!result.body)return;
  const reader=result.body.pipeThrough(new TextDecoderStream()).getReader();
  let text='';
  try{
   while(!signal.aborted){
    const {value,done}=await reader.read();
    if(done)break;
    text+=(value||'').replace(/\r/g,'');
    const blocks=text.split('\n\n');
    text=blocks.pop();
    for(const block of blocks){
     const rows=block.split('\n');
     const timing=rows.findIndex(row=>row.includes('-->'));
     if(timing<0)continue;
     const [a,b]=rows[timing].split('-->');
     const from=timestamp(a),to=timestamp(b.trim().split(/\s/)[0]);
     if(Number.isFinite(from)&&Number.isFinite(to)&&to>from)
      track.addCue(new VTTCue(start+from,start+to,rows.slice(timing+1).join('\n')));
    }
   }
  }finally{reader.releaseLock()}
 }catch(_error){/* playback can continue with bitmap captions or while text is being buffered */}
}
