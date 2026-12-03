"""Draw bounded, declarative teaching diagrams without executing model output."""
import math
import re

import numpy as np
from PIL import Image, ImageDraw

from app.video.fonts import load_font
from app.video.layout import fit_text


def _number(value, default):
    try:
        value = float(value)
    except (ValueError, TypeError):
        return default
    return min(1, max(0, value)) if math.isfinite(value) else default


def plan(scene, words, duration):
    raw = scene.get("motion_diagram")
    if not raw and scene.get("visual_type") == "process":
        data = scene.get("visual_data") or {}
        steps = data.get("steps") if isinstance(data, dict) else None
        if isinstance(steps, list):
            labels = [v.strip() for v in steps if isinstance(v, str) and v.strip()][:4]
            objects = []
            for index, label in enumerate(labels):
                x = .08 + .84 * (index % 2)
                y = .1 + .72 * (index // 2)
                objects.append(dict(label=label, shape="ring", x=x, y=y,
                                    at=index / len(labels), cue=label.split()[0]))
            raw = {"objects": objects}
    if not isinstance(raw, dict) or not isinstance(raw.get("objects"), list):
        return None
    tokens = [(re.sub(r"[^\w]", "", str(w.get("word", "")).lower()), float(w["start"])) for w in words if "start" in w]
    items = []
    for obj in raw["objects"][:8]:
        if not isinstance(obj, dict) or not isinstance(obj.get("label"), str):
            continue
        label = obj["label"].strip()[:42]
        if not label:
            continue
        x, y = _number(obj.get("x"), .5), _number(obj.get("y"), .5)
        cue = str(obj.get("cue", "")).strip().lower()
        start = next((t / max(duration, .1) for word, t in tokens if word == cue and cue), _number(obj.get("at"), 0))
        items.append(dict(label=label, shape=obj.get("shape") if obj.get("shape") in ("ring","block","arrow") else "dot",
                          x=x, y=y, end_x=_number(obj.get("end_x"), x), end_y=_number(obj.get("end_y"), y),
                          at=min(.87,max(0,start)), tone=1 if obj.get("tone") == "contrast" else 0))
    if len(items) < 2:
        return None
    return {"title": str(scene.get("slide_title") or "Concept"), "items":items}


def frame(size, spec, progress):
    w,h = size
    u = min(w/1000,h/650)
    img = Image.new("RGB", size, "#11292e")
    d = ImageDraw.Draw(img)
    def lines(text, x, y, width, height, sizes, color):
        font, wrapped, spacing = fit_text(text, load_font, width, height, sizes)
        for i,line in enumerate(wrapped):
            d.text((x,y+i*spacing),line,font=font,fill=color,anchor="mt")
    lines(spec["title"],w/2,h*.06,w*.86,h*.18,[int(u*n) for n in (38,32,26)],"#ebf5ef")
    def position(x,y):
        return (w*(.14+.72*x),h*(.27+.39*y))
    for item in spec["items"]:
        p = min(1,max(0,(progress-item["at"])/.24))
        if p == 0 and progress < item["at"]:
            continue
        ease = p*p*(3-2*p)
        x0,y0 = position(item["x"],item["y"])
        x1,y1 = position(item["end_x"],item["end_y"])
        x,y = x0+(x1-x0)*ease,y0+(y1-y0)*ease
        color = ("#81dbc6","#ffbd83")[item["tone"]]
        r = max(4,int(u*(9+4*ease)))
        box=(x-r,y-r,x+r,y+r)
        if item["shape"] == "arrow" and (x1!=x0 or y1!=y0):
            d.line((x0,y0,x,y),fill=color,width=max(2,int(3*u)))
            angle=math.atan2(y1-y0,x1-x0)
            d.polygon([(x,y)]+[(x-r*math.cos(angle+a),y-r*math.sin(angle+a)) for a in (-.5,.5)],fill=color)
        elif item["shape"] == "block":
            d.rounded_rectangle(box,radius=3,fill=color)
        else:
            d.ellipse(box,outline=color,width=3,fill=None if item["shape"]=="ring" else color)
        lines(item["label"],x,y+r+5,w*.25,h*.10,[max(10,int(u*n)) for n in (22,18,15)],"#e1eee9")
    return np.asarray(img)
