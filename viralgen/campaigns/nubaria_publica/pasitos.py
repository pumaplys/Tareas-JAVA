"""Reproduce Pasitos en el musgo con osciladores; sin muestras, red ni dependencias."""
from array import array
from bisect import bisect_right
from math import exp, sin, sqrt, tau
from pathlib import Path
import sys
import wave

HZ, COUNT = 48000, 2161854
SCORE = [(.25,50,[69,73,71]),(3.35,55,[71,74]),(6.6,52,[67,71,69]),
         (9.5,57,[73,69]),(17.6,50,[66,69,76]),(21.3,55,[74,71]),
         (24.7,52,[67,71,74]),(28.1,57,[73,76]),(31.7,55,[71,74,78]),
         (35.7,52,[76,71]),(39.1,57,[73,76,69]),(42.4,50,[69,66,62])]


def compose(path):
    left, right = (array('d',[0])*COUNT for _ in range(2))
    def note(at, midi, seconds, gain, pan, mallet):
        i = round(at * HZ)
        freq = 2**((midi-69)/12)
        l, r = sqrt((1-pan)/2), sqrt((1+pan)/2)
        for j in range(min(round(seconds*HZ),COUNT-i)):
            t=j/HZ
            phase=tau*t*440*freq
            if mallet:
                env=(1-exp(-58*t))*exp(-2.6*t)
                v=sin(phase)+.23*sin(phase*2)+.08*sin(phase*3.01)
            else:
                env=(1-exp(-7*t))*exp(-1.3*t)
                v=sin(phase)+.27*sin(phase*2)
            s=gain*v*env*min(1,max(0,(seconds-t)/.18))
            left[i+j]+=s*l
            right[i+j]+=s*r
    for i,(start,bass,notes) in enumerate(SCORE):
        note(start,bass,2.1,.033,-.18,False)
        for k,m in enumerate(notes):
            note(start+.27+[0,.55,1.39][k],m,1.42,.046 if k==0 else .038,(-1)**(k+i)*.3,True)
    breaks=[0,.2,10.75,11.06,17.33,17.65,44.2,45.038625]
    gains=[0,1,1,0,0,1,1,0]
    with wave.open(str(path),'wb') as w:
        w.setparams((2,2,HZ,0,'NONE','not compressed'))
        for start in range(0,COUNT,HZ):
            pcm=array('h')
            for j in range(start,min(start+HZ,COUNT)):
                t=j/HZ; k=bisect_right(breaks,t)-1
                g=gains[k]+(gains[k+1]-gains[k])/(breaks[k+1]-breaks[k])*(t-breaks[k])
                pcm.extend((round(left[j]*g*32767),round(right[j]*g*32767)))
            if sys.byteorder!='little': pcm.byteswap()
            w.writeframes(pcm.tobytes())
