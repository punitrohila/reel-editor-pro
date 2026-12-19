"""Measure portrait titles at the studio's 540x960 logical resolution."""
import argparse
import json
import os
from pathlib import Path
from PIL import ImageFont

def fit(text,width,size=42,minimum=24):
    if not isinstance(text,str) or not text.strip() or len(text)>150 or not 1<=width<=540:
        raise ValueError("invalid label or available width")
    if not 1<=minimum<=size<=108:raise ValueError("invalid font size range")
    folder=Path(os.environ["WINDIR"])/"Fonts"
    fontfile=next(f for f in (folder/"Nirmala.ttc",folder/"Nirmala.ttf") if f.is_file())
    for px in range(size,minimum-1,-1):
        font=ImageFont.truetype(str(fontfile),px)
        advance=max(font.getlength(text),font.getbbox(text)[2])
        if advance<=width:return dict(size=px,width=round(advance,2),limit=width)
    raise ValueError("label would require unreadably small type")

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("text");p.add_argument("--width",type=int,default=448)
    a=p.parse_args();print(json.dumps(fit(a.text,a.width)))

