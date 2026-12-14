"""Run with the same Python environment that has requirements.txt installed."""
import os
from pathlib import Path
os.chdir(Path(__file__).resolve().parent)
import PyInstaller.__main__
PyInstaller.__main__.run([
    '--specpath',str(Path.cwd()),'--workpath',str(Path.cwd()/'build'),'--distpath',str(Path.cwd()/'dist'),'--noconfirm','--onefile','--windowed','--noupx','--name','WWI','--version-file','version.txt',
    '--icon','assets/wwi.ico','--add-data','assets;assets',
    '--add-data','SOURCES.txt;.','--add-data','notices;notices',
    '--hidden-import','webview.platforms.edgechromium','--hidden-import','webview.platforms.winforms',
    '--exclude-module','PIL','--exclude-module','tkinter','--exclude-module','PyQt5',
    '--exclude-module','cefpython3','--exclude-module','bs4','--exclude-module','imageio_ffmpeg',
    'wwi.py'
])

