"""An offline packaged test. Uses an isolated profile, never a user's library."""
import tempfile
import time
import logging
from pathlib import Path
from catalog import ROOT, restored
from releases import BundleError, is_bundle, lt, verified_file
from featured import HOME_LIMIT


def check_single_film(folder):
    assert is_bundle('Матрица: Трилогия (1999–2003) BDRip 1080p')
    assert is_bundle('Индиана Джонс / Indiana Jones [1981 1984 1989 BluRay]')
    assert not is_bundle('Raiders of the Lost Ark (1981) BluRay 1080p')
    # A missing anthology label may never bypass the check of the actual torrent file list.
    file_size=8*1024**2
    raw={b'info':{b'name':b'Raiders',b'piece length':1048576,b'pieces':b'1'*320,
        b'files':[{b'length':file_size,b'path':[b'Raiders (1981).mkv']},
                  {b'length':file_size,b'path':[b'Temple of Doom (1984).mkv']}]}}
    info=lt.load_torrent_buffer(lt.bencode(raw)).ti
    variant={'hash':str(info.info_hashes().v1),'filename':'Raiders (1981).mkv','index':0}
    try:
        verified_file(info,variant,folder)
    except BundleError:
        return
    raise AssertionError('Multiple films accepted')


def check(run):
    result=[]
    def verify(w,engine,api):
        js=w.evaluate_js
        try:
            for i in range(65):
                if js('window.wwcReady===true'):break
                time.sleep(.15)
            assert js("document.title.startsWith('WWI')")
            assert 0<=js("document.querySelectorAll('.row').length")<=HOME_LIMIT
            assert js("el('num')===null")
            assert js("document.querySelector('.brand')===null")
            assert not engine.conf['background']
            assert not (ROOT/'showcase.json').exists()
            assert not (ROOT/'torrents').exists()
            assert (ROOT/'assets'/'wwi.ico').is_file()
            assert 'Паровоз' in restored({'id':'ia-TheGeneral','ru':'Генерал','variants':[{}]})['ru']
            clip=engine.home/'Test.mp4'
            clip.touch()
            assert engine.add_local([clip])==1
            mid=next(iter(engine.library))
            engine.action(mid,'favorite')
            engine.action(mid,'watchlist')
            engine.profile_bio('', 'Tester')
            js("document.querySelector('#profileNav [data-a=profile]').click()")
            time.sleep(.6)
            assert js("document.querySelectorAll('.top-slot').length")==10
            assert js("document.querySelector('#profileNav button').title")== 'Tester'
            js("document.querySelector('[data-folder=favorites]').click()")
            assert js("document.querySelectorAll('.row').length")==1
            assert js("document.querySelector('.row [data-a=favorite]').getAttribute('aria-pressed')")=='true'
            assert js("document.querySelector('.row [data-a=top] svg').getAttribute('fill')")=='none'
            js("document.querySelector('.row [data-a=top]').click()")
            time.sleep(.6)
            assert js("document.querySelectorAll('.profile-top article').length")==1
            assert js("document.querySelector('.row [data-a=top] svg').getAttribute('fill')")=='currentColor'
            engine.position(mid,58,60)
            assert engine.get_position(mid,engine.library[mid]['m'])==[58,60]
            engine.position(mid,0,60,finished=True)
            assert engine.get_position(mid,engine.library[mid]['m'])==[0,60]
            engine.rate(mid,7)
            assert engine.snapshot(True)['ratings'][0]['score']==7
            assert engine.snapshot(True)['watchlist'][0]['id']==mid
            js("document.querySelector('.row [data-a=rate]').click()")
            time.sleep(.2)
            assert js("document.querySelectorAll('.rating-choices .filled').length")==0
            js("document.querySelectorAll('[data-score]')[4].dispatchEvent(new Event('pointerenter'))")
            assert js("document.querySelectorAll('.rating-choices .filled').length")==5
            js("document.querySelectorAll('[data-score]')[4].click()")
            time.sleep(.4)
            assert engine.snapshot(True)['ratings'][0]['score']==5
            js("document.querySelectorAll('[data-score]')[7].dispatchEvent(new Event('pointerenter'))")
            assert js("document.querySelectorAll('.rating-choices .filled').length")==5
            js("el('modal').close()")
            js("""window.testOptions=api.options;
                api.options=async()=>({items:[{token:'test',label:'720p',size:1200,original:true}]});
                variants(s.favorites[0].id,'download')""")
            time.sleep(.3)
            assert js("document.querySelectorAll('#modal .dialogActions button').length")==2
            assert js("document.querySelector('#modal [data-a=start]')!==null")
            assert js("document.querySelector('#modal [data-a=watch-now]')===null")
            js("variants(s.favorites[0].id,'watch')")
            time.sleep(.3)
            assert js("document.querySelectorAll('#modal .dialogActions button').length")==2
            assert js("document.querySelector('#modal [data-a=watch-now]')!==null")
            assert js("document.querySelector('#modal [data-a=start]')===null")
            js("el('modal').close();api.options=window.testOptions")
            js("s.page='movies';s.movies=[s.library[0].m];s.query='';draw()")
            assert js("document.querySelector('.row [data-a=rate] svg')!==null")
            assert js("document.querySelector('.row [data-a=top]')!==null")
            assert js("document.querySelector('.row [data-a=watchlist] svg').getAttribute('fill')")=='currentColor'
            engine.preferences('view','grid')
            js("s.page='library';s.conf.view='grid';draw()")
            engine.watched['online-test']=dict(m=dict(engine.library[mid]['m'],id='online-test',source='Cinemeta',imdb_rating=None),
                                               token='online-test',mode='original',added=time.time())
            js("api.state(true).then(d=>{merge(d);draw()})")
            time.sleep(.45)
            assert js("document.querySelector('.tile[data-id=online-test] .tile-actions [data-a=variants]:enabled')!==null")
            assert js("""(()=>{
                const tile=document.querySelector('.tile:has(.has-score)');
                if(tile.querySelector('[data-a=forget]'))return false;
                const rate=tile.querySelector('.tile-footer .has-score').getBoundingClientRect();
                const poster=tile.querySelector('.tile-poster .cover').getBoundingClientRect();
                return poster.bottom-rate.bottom<12 && poster.right-rate.right<10;
            })()""")
            assert js("!el('hideCardControls').checked")
            js("el('hideCardControls').click()")
            time.sleep(.4)
            assert engine.conf['hide_card_controls']
            assert js("!!document.querySelector('.tile .cover') && !document.querySelector('.tile button')")
            js("""window.originalOpenPlayer=openPlayer;window.openedFilm=null;openPlayer=id=>window.openedFilm=id;
                document.querySelector('.tile:has(img[src*="local-"]) .cover').click()""")
            assert js("window.openedFilm") == mid
            js("openPlayer=window.originalOpenPlayer")
            assert js("el('hideCardControls').parentElement.nextElementSibling.dataset.a")=='sort'
            js("el('hideCardControls').click()")
            time.sleep(.4)
            assert not engine.conf['hide_card_controls']
            assert js("document.querySelector('.tile [data-a=rate]')!==null")
            js("s.conf.view='list';draw()")
            assert js("""(()=>{
                const card=document.querySelector('.row[data-id=online-test]');
                const top=selector=>card.querySelector(selector).getBoundingClientRect().top;
                return Math.abs(top('.card-watch')-top('[data-a=favorite]'))<1 &&
                    Math.abs(top('.card-watch')-top('[data-a=watchlist]'))<1 &&
                    Math.abs(top('.card-download')-top('[data-a=top]'))<1 &&
                    Math.abs(top('[data-a=rate]')-top('.card-download'))<1 && card.querySelectorAll('[data-a=rate]').length===1;
            })()""")
            assert js("""(()=>{
                const card=document.querySelector('.row.has-personal-score');
                const buttons=card.querySelectorAll('[data-a=rate]');
                const score=buttons[1].getBoundingClientRect();
                const rate=buttons[0].getBoundingClientRect();
                const download=card.querySelector('.card-download').getBoundingClientRect();
                const unrated=document.querySelector('.row[data-id=online-test] .row-rate svg');
                const row=card.getBoundingClientRect();
                return buttons.length===2 && !buttons[0].textContent.trim() && buttons[1].textContent.includes(' / 10') &&
                    buttons[0].querySelector('svg').innerHTML!==unrated.innerHTML && Math.abs(rate.top-download.top)<1 &&
                    !card.querySelector('[data-a=forget]') && row.right-score.right<2 &&
                    row.bottom-score.bottom<12;
            })()""")
            js("""window.openVideoMenu=id=>document.querySelector('article[data-id="'+id+'"]').dispatchEvent(
                new MouseEvent('contextmenu',{bubbles:true,cancelable:true,clientX:40,clientY:100}));""")
            js(f"openVideoMenu('{mid}')")
            assert js("document.querySelectorAll('#menu button:enabled').length")==2
            js("document.querySelector('#menu [data-a=delete-device]').click()")
            assert clip.is_file()
            js("document.querySelector('#modal [data-a=yes-delete-device]').click()")
            time.sleep(.45)
            assert not clip.exists() and mid in engine.library
            clip.touch()
            js(f"openVideoMenu('{mid}')")
            js("document.querySelector('#menu [data-a=delete-library]').click()")
            js("document.querySelector('#modal [data-a=yes-delete-library]').click()")
            time.sleep(.45)
            assert not clip.exists() and mid not in engine.library
            assert 'online-test' in engine.watched
            engine.profile_bio('Test bio')
            assert engine.profile['bio']=='Test bio'
            check_single_film(engine.home)
            engine.preferences('volume',43)
            assert engine.snapshot(True)['conf']['volume']==43
            js("document.querySelector('[data-a=settings]').click()")
            time.sleep(.6)
            assert js("document.querySelectorAll('.setting').length")==7
            assert js("!document.querySelector('[data-a=icon_set]')")
            js("document.querySelector('[data-a=theme]').click()")
            assert js("el('menu').querySelectorAll('button').length")==4
            js("el('menu').querySelectorAll('button')[2].click()")
            time.sleep(.45)
            assert js("document.documentElement.dataset.theme==='chalk'")
            assert js("getComputedStyle(document.body).backgroundImage.includes('chalkboard.jpg')")
            assert js("getComputedStyle(document.querySelector('#nav svg')).filter.includes('pencil-icon')")
            assert js("getComputedStyle(document.querySelector('#profileNav .profile-nav')).clipPath.startsWith('polygon(')")
            assert js("getComputedStyle(document.querySelector('#profileNav .avatar')).filter")=='none'
            assert not (ROOT/'assets'/'wwi-sketch.ico').exists()
            assert not (ROOT/'file_icon.py').exists()
            js("document.querySelector('[data-a=theme]').click();el('menu').querySelectorAll('button')[3].click()")
            time.sleep(.45)
            assert js("document.documentElement.dataset.theme==='gradient'")
            assert js("getComputedStyle(document.querySelector('#nav svg')).filter")=='none'
            assert js("getComputedStyle(document.body).backgroundColor")=='rgb(255, 255, 255)'
            js("""document.querySelector('[data-color=gradient_start]').value='#005699';
                document.querySelector('[data-color=gradient_start]').dispatchEvent(new Event('input',{bubbles:true}));
                document.querySelector('[data-color=gradient_start]').dispatchEvent(new Event('change',{bubbles:true}));
                document.querySelector('[data-color=gradient_end]').value='#ff9c12';
                document.querySelector('[data-color=gradient_end]').dispatchEvent(new Event('input',{bubbles:true}));
                document.querySelector('[data-color=gradient_end]').dispatchEvent(new Event('change',{bubbles:true}));""")
            time.sleep(.45)
            assert engine.conf['gradient_start']=='#005699'
            assert engine.conf['gradient_end']=='#ff9c12'
            assert js("getComputedStyle(document.querySelector('.gradient-preview')).backgroundImage")=='linear-gradient(112deg, rgb(0, 86, 153), rgb(255, 156, 18))'
            assert js("document.querySelector('[data-a=animations]').getAttribute('aria-checked')")=='true'
            js("document.querySelector('[data-a=animations]').click()")
            time.sleep(.3)
            assert js("document.documentElement.classList.contains('no-animations')")
            assert js("document.querySelector('[data-a=background]').getAttribute('aria-checked')")=='false'
            js("document.querySelector('[data-a=lang]').click();document.querySelectorAll('#menu button')[1].click()")
            time.sleep(.5)
            js("document.querySelector('[data-a=library]').click()")
            time.sleep(.5)
            assert js("getComputedStyle(document.querySelector('.tile .square')).color")=='rgb(32, 32, 50)'
            js("document.querySelector('[data-a=movies]').click()")
            time.sleep(.5)
            assert js("document.documentElement.lang")=='en'
            result.append(0)
        except Exception:
            logging.exception('Self-test')
        finally:w.destroy()
    folder=Path(tempfile.mkdtemp(prefix='wwc-check-'))
    run(folder,verify,hidden=True)
    return 0 if result else 1

