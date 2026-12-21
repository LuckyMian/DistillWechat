from PIL import Image, ImageDraw, ImageFont
import numpy as np

def synthetic(title,body,dark=False):
    bg,side,rail,ink,divider,muted=(30,58,45,236,42,125) if dark else (245,232,218,24,211,156)
    image=Image.new('L',(884,641),bg)
    draw=ImageDraw.Draw(image)
    draw.rectangle((0,0,60,640),rail)
    draw.rectangle((61,0,300,640),side)
    font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',14)
    for j,name in enumerate(('模拟项目','模拟忽略','其他会话')):
        y=94+65*j
        draw.rectangle((73,y,108,y+35),110)
        draw.text((118,y),name,font=font,fill=ink)
        draw.text((250,y),'13:42',font=font,fill=muted)
        draw.text((118,y+21),'消息预览',font=font,fill=muted)
    if title:
        draw.line((301,79,883,79),divider)
        draw.line((301,496,883,496),divider)
        draw.text((318,42),title,font=ImageFont.truetype('C:/Windows/Fonts/msyh.ttc',18),fill=ink)
        draw.text((345,130),body,font=font,fill=ink)
        draw.text((345,550),'输入草稿',font=font,fill=ink)
    return np.array(image.convert('RGB'))
