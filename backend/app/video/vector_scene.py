"""Data-only vector timelines: the script supplies geometry, never executable code."""
import math
import re

import numpy as np
from PIL import Image, ImageDraw
from app.video.fonts import load_font
from app.video.layout import fit_text


FORMAT = """Use a vector_scene object with a layers array (3 to 14 layers).
Each layer is a named feature of ONE diagram, drawn back to front:
{"shape":"ellipse|box|line|polygon|arrow","label":"optional short label","color":"teal|amber|blue|rose|paper",
 "points":[[x,y],[x,y]],"at":0,"cue":"spoken word","dx":0,"dy":0,"scale":1,"turn":0}.
Coordinates range from 0 to 100 across/down the diagram. For ellipses and boxes supply opposite
corners; for arrows supply tail and tip; for lines and polygons trace the actual outline with vertices.
dx,dy translate a layer in these units, scale changes its final size, turn rotates in degrees.
at is the start fraction 0..0.85; cue optionally matches narration. Compose the actual apparatus,
structure, specimen or process. Make related layers align. Draw at least one recognisable contour
or multi-part structure and animate the change the speaker describes. Leave room beneath named
features for labels. Use shapes with no labels for supporting geometry. Keep related scenes in
the same coordinate system. Never invent data or imply physical movement for a purely logical relation."""


COLORS = {"teal":"#78d7bb","amber":"#ffbf79","blue":"#8ac6ef","rose":"#f29fa7","paper":"#d6e3d7"}


def number(v, default, low, high):
    try:
        v = float(v)
    except (TypeError, ValueError, OverflowError):
        return default
    return min(high,max(low,v)) if math.isfinite(v) else default


def plan(scene, words, duration):
    raw = scene.get("vector_scene")
    if not isinstance(raw, dict) or not isinstance(raw.get("layers"), list):
        return None
    timings = {}
    for word in words or []:
        token = re.sub(r"[^\w]", "", str(word.get("word","")).casefold())
        if token:
            timings.setdefault(token, number(word.get("start"),0,0,duration)/max(.01,duration))
    layers = []
    for layer in raw["layers"][:14]:
        if not isinstance(layer, dict):
            continue
        shape = layer.get("shape")
        pts = layer.get("points")
        if shape not in ("ellipse","box","line","polygon","arrow") or not isinstance(pts,list):
            continue
        pts = [(number(p[0],0,0,100),number(p[1],0,0,100)) for p in pts[:32] if isinstance(p,list) and len(p)==2]
        if shape in ("ellipse","box","arrow"):
            pts = pts[:2]
        if len(set(pts)) < (3 if shape=="polygon" else 2):
            continue
        at = number(layer.get("at"),0,0,.85)
        cue = str(layer.get("cue","")).casefold().strip()
        layers.append(dict(shape=shape,points=pts,label=str(layer.get("label") or "")[:38],
                           color=COLORS.get(str(layer.get("color")),COLORS["teal"]),
                           at=min(.85,timings.get(cue,at)),dx=number(layer.get("dx"),0,-90,90),
                           dy=number(layer.get("dy"),0,-90,90),scale=number(layer.get("scale"),1,.15,4),
                           turn=number(layer.get("turn"),0,-360,360)))
    if len(layers)<3 or not any(l["label"] for l in layers):
        return None
    layers[0]["at"]=0
    return dict(title=str(scene.get("slide_title") or ""), layers=layers)


def frame(size, spec, progress):
    w,h=size
    image=Image.new("RGB",size,"#10282e")
    draw=ImageDraw.Draw(image)
    u=min(w/1000,h/650)
    font,lines,spacing=fit_text(spec["title"],load_font,w*.9,h*.14,[max(10,round(u*n)) for n in (36,30,24)])
    for i,line in enumerate(lines):
        draw.text((w/2,h*.045+i*spacing),line,font=font,fill="#e5f3ed",anchor="mt")
    # Uniform scale preserves angles and apparatus proportions in either orientation.
    sx=min(w*.82,h*.98)/100
    sy=sx*.60
    labels=[]
    for layer in spec["layers"]:
        at=layer["at"]
        if progress<at:
            continue
        t=min(1,(progress-at)/min(.26,1-at))
        t=t*t*(3-2*t)
        pts=np.array(layer["points"],dtype=float)*[sx,sy]
        center=(pts.min(axis=0)+pts.max(axis=0))/2
        kind=layer["shape"]
        if kind in ("box","ellipse"):
            lo,hi=pts.min(axis=0),pts.max(axis=0)
            if kind=="ellipse":
                angles=np.linspace(0,2*math.pi,65)
                pts=center+np.column_stack((np.cos(angles),np.sin(angles)))*(hi-lo)/2
            else:
                pts=np.array([lo,(hi[0],lo[1]),hi,(lo[0],hi[1]),lo])
        angle=math.radians(layer["turn"]*t)
        rotation=np.array([[math.cos(angle),math.sin(angle)],[-math.sin(angle),math.cos(angle)]])
        pts=(pts-center)@rotation*(1+(layer["scale"]-1)*t)+center
        pts += [w/2-50*sx+layer["dx"]*sx*t,h*.46-50*sy+layer["dy"]*sy*t]
        color=layer["color"]
        points=[tuple(p) for p in pts]
        if kind in ("box","ellipse","polygon"):
            tint=tuple(int(color[i:i+2],16)//3 for i in (1,3,5))
            draw.polygon(points,fill=tint)
            draw.line(points+[points[0]],fill=color,width=max(2,round(u*2)))
        else:
            # Stroke reveal follows the geometry of the supplied path.
            n=(len(pts)-1)*min(1,.04+t*2)
            j=min(int(n),len(pts)-2)
            tip=pts[j]+(pts[j+1]-pts[j])*(n-j)
            draw.line(points[:j+1]+[tuple(tip)],fill=color,width=max(2,round(u*4)))
            if kind=="arrow":
                a=math.atan2(*(pts[-1]-pts[0])[::-1])
                draw.polygon([tuple(tip)]+[(tip[0]-12*u*math.cos(a+b),tip[1]-12*u*math.sin(a+b)) for b in (-.45,.45)],fill=color)
        if layer["label"]:
            labels.append((pts.mean(axis=0)[0],pts[:,1].max()+5*u,layer["label"]))
    occupied=[]
    for x,y,label in labels:
        font=load_font(max(12,round(17*u)))
        length=draw.textlength(label,font=font)
        x=min(w-length/2-5,max(length/2+5,x))
        y=max(h*.17,min(h*.75,y))
        for candidate in [y,y+23*u,y-23*u,y+46*u,y-46*u]:
            rect=(x-length/2-3,candidate-2,x+length/2+3,candidate+19*u)
            if h*.16<=candidate<=h*.78 and all(rect[2]<a or rect[0]>c or rect[3]<b or rect[1]>d for a,b,c,d in occupied):
                occupied.append(rect)
                draw.rectangle(rect,fill="#10282e")
                draw.text((x,candidate),label,font=font,fill="#eff8f3",anchor="mt")
                break
    return np.asarray(image)


def process_plan(scene, words, duration):
    """A legible process timeline from supplied steps when no custom geometry is available."""
    data = scene.get("visual_data")
    if scene.get("visual_type") != "process" or not isinstance(data, dict):
        return None
    steps = data.get("steps")
    if not isinstance(steps, list):
        return None
    steps = [step.strip() for step in steps if isinstance(step, str) and step.strip()][:4]
    if len(steps) < 2:
        return None
    layers = []
    for i, text in enumerate(steps):
        x, y = [(18, 17), (81, 17), (81, 73), (18, 73)][i]
        at = .76 * i / (len(steps)-1)
        if i:
            px, py = previous
            layers.append(dict(shape="arrow", points=[[px+(x-px)*.17, py+(y-py)*.32],
                                                       [x-(x-px)*.17, y-(y-py)*.24]], at=max(0,at-.16)))
        layers.append(dict(shape="ellipse", points=[[x-6,y-8],[x+6,y+8]], label=text,
                           at=at,cue=text.split()[0],color="amber" if i==len(steps)-1 else "teal"))
        previous=x,y
    return plan({**scene,"vector_scene":{"layers":layers}},words,duration)
