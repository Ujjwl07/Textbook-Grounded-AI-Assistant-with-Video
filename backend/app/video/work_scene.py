"""Animated constant-force work diagram. Keep displacement fixed while varying force direction."""
import math
import re

import numpy as np
from PIL import Image, ImageDraw

from app.video.fonts import load_font


def matches(scene):
    formula = re.sub(r"[\\\s{}_*·]", "", str(scene.get("formula_latex", "")).lower())
    return bool(re.search(r"w=fdcos|w=fscos", formula))


def angle_at(time, duration, words):
    """Reach vertical at the spoken perpendicular cue, holding each endpoint."""
    midpoint = duration * .5
    for word in words:
        if str(word.get("word", "")).lower().strip(".,!?") == "perpendicular":
            midpoint = max(duration * .15, min(duration * .85, float(word["start"])))
            break
    return round(np.interp(time, [duration * .08, midpoint, duration * .94], [0, 90, 180]))


def draw_frame(size, angle):
    w, h = size
    unit = min(w / 1280, h / 720)
    ink, mint, gold = "#eaf4f1", "#6de2bd", "#f8ca83"
    image = Image.new("RGB", size, "#142e33")
    draw = ImageDraw.Draw(image)
    x, y = w // 2, int(h * .48)
    def text(at, message, scale, color=ink):
        draw.text(at, message, font=load_font(max(16, int(scale * unit))), fill=color, anchor="mm")
    def arrow(origin, end, color):
        ax, ay = origin
        bx, by = end
        direction = math.atan2(by - ay, bx - ax)
        draw.line((ax, ay, bx, by), fill=color, width=max(2, int(5 * unit)))
        head = 16 * unit
        draw.polygon([(bx, by)] + [(bx-head*math.cos(direction+a), by-head*math.sin(direction+a)) for a in (-.48,.48)], fill=color)
    text((x, h * .10), "Work by a constant force", 43)
    draw.line((w*.12,y+30*unit,w*.88,y+30*unit),fill="#809b9b",width=2)
    draw.rounded_rectangle((x-49*unit,y-28*unit,x+49*unit,y+28*unit),radius=6,fill="#688b90")
    radians = math.radians(angle)
    end = (x+148*unit*math.cos(radians), y-148*unit*math.sin(radians))
    arrow((x,y), end, gold)
    text((end[0],end[1]-21*unit), "F", 24, gold)
    arrow((x-100*unit,y+60*unit),(x+100*unit,y+60*unit),mint)
    text((x,y+83*unit),"Displacement",23,mint)
    text((x,h*.70),f"θ = {angle}°     W = Fd cos θ",34)
    half = w*.25
    value = math.cos(radians)
    yy = h*.77
    draw.line((x-half,yy,x+half,yy),fill="#526f73",width=4)
    draw.line((x,yy,x+half*value,yy),fill=mint if value>=0 else gold,width=8)
    draw.line((x,yy-10,x,yy+10),fill=ink,width=2)
    return np.asarray(image)
