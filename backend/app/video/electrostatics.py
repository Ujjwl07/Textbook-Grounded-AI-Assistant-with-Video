"""A continuous two-charge experiment for the introductory electrostatics lesson."""

import numpy as np
from PIL import Image, ImageDraw

from app.video.fonts import load_font


STAGES = [
    ("HOOK", "Which way will they move?", "Two positive charges are held apart. If released, will they approach each other or move apart? Predict before the arrows appear."),
    ("CONCEPT", "Like charges repel", "Like charges repel. The two electric forces act along the line joining the charges. Their arrows point in opposite directions and have equal lengths."),
    ("EXAMPLE", "Double the separation", "Keep the charges unchanged. Double the distance between their centres. The arrows shrink. By Coulomb’s inverse square law, each force falls to one quarter of its original magnitude."),
    ("MEMORY", "Reverse one charge", "Now hold the distance fixed and reverse the sign of the right charge. The charges attract. Each force points toward the other charge. Changing only the sign reverses the direction and preserves the magnitude."),
    ("NEET_ALERT", "Predict the force", "Keep the opposite charges. Bring them back to the original separation. What happens to the force? Halving the distance makes the attraction four times as strong. Use the signs for direction and the separation for magnitude."),
]


def storyboard():
    return [dict(part=part, slide_title=title, narration_text=text, electro_stage=i,
                 slide_bullets=[], visual_type="none") for i, (part, title, text) in enumerate(STAGES)]


def frame(size, stage, t):
    w, h = size
    image = Image.new("RGB", size, "#10252d")
    d = ImageDraw.Draw(image)
    u = min(w / 1000, h / 650)
    def label(x, y, text, px, color="#e6f1eb"):
        d.text((x, y), text, font=load_font(round(px*u)), fill=color, anchor="mm")
    def ease(v):
        v = min(1, max(0, v))
        return v*v*(3-2*v)
    move = ease((t-.13)/.52)
    ratio = [1, 1, 1+move, 2, 2-move][stage]
    opposite = stage == 4 or (stage == 3 and t >= .26)
    y = h*.47
    label(w/2,h*.09,"ELECTROSTATICS   /   COULOMB’S LAW",16,"#9bc5b8")
    label(w/2,h*.19,STAGES[stage][1],38)
    radius = 31*u
    dx = w*.125*ratio
    for side in (-1, 1):
        x = w/2 + side*dx
        negative = opposite and side == 1
        color = "#87c4ff" if negative else "#ffc780"
        d.ellipse((x-radius,y-radius,x+radius,y+radius), fill=color)
        label(x,y,"−" if negative else "+",36,"#132b31")
        if stage or t>.7:
            direction = -side if opposite else side
            start = x + direction*(radius+5*u)
            end = start + direction*(w*.073 / ratio**2)
            d.line((start,y,end,y),fill=color,width=max(3,round(4*u)))
            d.polygon([(end,y),(end-direction*9*u,y-6*u),(end-direction*9*u,y+6*u)],fill=color)
    by = y+65*u
    for x in (w/2-dx,w/2+dx):
        d.line((x,by-6*u,x,by+6*u), fill="#a3bab8",width=2)
    d.line((w/2-dx,by,w/2+dx,by),fill="#a3bab8",width=2)
    label(w/2,by+22*u,f"Separation   {ratio:.2f} r",19)
    if stage >= 2:
        label(w/2,h*.72,f"Force magnitude   {1/ratio**2:.2f} F₀",27,"#b9e9cd")
    return np.asarray(image)
