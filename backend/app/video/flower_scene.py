"""Flowering-plant reproduction, from pollen transfer to double fertilisation."""
import math
import re

import numpy as np
from PIL import Image, ImageDraw

from app.video.fonts import load_font


LESSON = [
    ("HOOK", "From anther to stigma", "Follow one pollen grain. It leaves the anther and lands on a receptive stigma. This transfer is pollination. The grain has reached the flower’s receiving surface, but fertilisation has yet to happen."),
    ("CONCEPT", "A tube grows through the style", "A compatible pollen grain germinates on the stigma. Its pollen tube grows through the style towards the ovary. Watch the growing tip. The tube provides a passage for the two male gametes."),
    ("EXAMPLE", "Into the ovule", "Inside the ovary, the pollen tube reaches an ovule. In the usual route it enters through the micropyle. It releases the two male gametes into a synergid of the embryo sac. Now follow their separate paths."),
    ("MEMORY", "Two fusions in one embryo sac", "One male gamete fuses with the egg to form a diploid zygote. The other fuses with the two polar nuclei in the central cell, forming the triploid primary endosperm nucleus. Together these events are called double fertilisation."),
    ("NEET_ALERT", "What develops next?", "Which product gives rise to the embryo? Follow the zygote. It develops into the embryo. The primary endosperm nucleus gives rise to the endosperm, which nourishes the developing embryo. The ovule develops into the seed."),
]


def matches(topic):
    name = " ".join(re.findall(r"[a-z]+", topic.lower()))
    return name in {"sexual reproduction in flowering plants", "reproduction in flowering plants", "double fertilisation", "double fertilization"}


def storyboard():
    return [dict(part=p, slide_title=t, narration_text=n, flower_stage=i, slide_bullets=[], visual_type="none")
            for i,(p,t,n) in enumerate(LESSON)]


def frame(size, stage, progress):
    w,h=size
    s=min(w/920,h/700)
    img=Image.new("RGB",size,"#102b29")
    d=ImageDraw.Draw(img)
    def pt(x,y): return (w/2+x*s,h*.42+y*s)
    def path(points,color,width):
        d.line([pt(*p) for p in points],fill=color,width=max(1,round(width*s)),joint="curve")
    def oval(x,y,rx,ry,color,outline=None):
        d.ellipse([pt(x-rx,y-ry),pt(x+rx,y+ry)],fill=color,outline=outline,width=max(1,round(2*s)))
    def label(x,y,text,sz,color="#eff4de"):
        d.text(pt(x,y),text,font=load_font(max(10,round(sz*s))),fill=color,anchor="mm")
    def ease(v):
        v=min(1,max(0,v))
        return v*v*(3-2*v)
    d.text((w/2,h*.09),LESSON[stage][1],font=load_font(round(36*s),True),fill="#eff4de",anchor="mm")
    gold,rose,mint="#ffc968","#f2a3ad","#90d9b8"
    if stage<3:
        # Section through the pistil. Tube enters the ovule from the side.
        oval(40,95,87,65,"#325f51",mint)
        path([(40,-102),(40,46)],"#5a977d",24)
        oval(40,-101,45,12,"#8fc7a0")
        path([(-205,73),(-195,-20),(-164,-61)],"#78a68a",7)
        oval(-165,-62,28,13,gold)
        oval(62,98,30,22,"#183d35",mint)
        label(-215,-98,"Anther",20); label(132,-105,"Stigma",20)
        label(120,-27,"Style",20); label(-96,113,"Ovary",20);label(157,99,"Ovule",20)
        q=ease(progress/.72) if stage==0 else 1
        oval(-164+204*q,-79-37*q-48*math.sin(math.pi*q),8,8,gold)
        points=[(40,-112),(40,-79),(38,-35),(42,20),(43,51),(24,70),(18,94),(32,101),(53,100)]
        if stage:
            fraction=ease(progress/.86)*.75 if stage==1 else .75+.25*ease(progress/.6)
            k=fraction*(len(points)-1); j=min(int(k),len(points)-2); a,b=points[j:j+2]
            end=(a[0]+(b[0]-a[0])*(k-j),a[1]+(b[1]-a[1])*(k-j))
            path(points[:j+1]+[end],gold,5)
            if stage==2:
                for offset in (-5,5): oval(end[0],end[1]+offset,3,3,rose)
    else:
        oval(0,20,245,125,"#244a42",mint)
        for y,caption in [(-44,"Egg"),(77,"Polar nuclei")]:
            dest=80
            q=ease((progress-(.05 if y<0 else .38))/.32) if stage==3 else 1
            x=-174+(dest+174)*q
            oval(dest,y,17,17,"#85b8b0")
            if y>0 and q<1: oval(dest+27,y,13,13,"#85b8b0")
            oval(x,15+(y-15)*q,9,9,gold)
            if q>=1: oval(dest,y,19,19,rose if y<0 else mint)
            if stage == 3 or progress < .18:
                label(5,y-29,caption if q<1 else ("Zygote · 2n" if y<0 else "Endosperm nucleus · 3n"),20)
        if stage == 4:
            growth = ease((progress - .18) / .55)
            if growth > 0:
                # Schematic zoom: embryo develops within surrounding nutritive tissue.
                oval(80, 15, 19+57*growth, 19+76*growth, "#497b62", mint)
                oval(80, -10, 8+15*growth, 13+18*growth, rose)
                path([(80,8),(75,16+22*growth),(84,19+36*growth)], rose, 5)
                label(-83, -30, "Embryo", 20, rose)
                label(-83, 47, "Endosperm", 20, mint)
        label(0,176,("Embryo sac" if stage==3 else "Zygote → embryo     ·     Ovule → seed"),22)
    return np.asarray(img)
