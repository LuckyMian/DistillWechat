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


def media_sample(dark=False):
    import cv2
    base=30 if dark else 245
    img=np.full((520,560,3),base,dtype=np.uint8)
    for y in (25,242,418):
        cv2.rectangle(img,(12,y),(48,y+36),(9,45,235),-1)
    img[45:195,65:265]=np.random.default_rng(13).integers(0,256,(150,200,3),dtype=np.uint8)
    bubble=47 if dark else 255
    cv2.rectangle(img,(65,418),(130,457),(bubble,)*3,-1)
    for x,y,r in [(128,309,55),(90,438,10)]:
        cv2.circle(img,(x,y),r,(10,190,255),-1)
        for sign in (-1,1):
            cv2.circle(img,(x+sign*r//3,y-r//4),max(1,r//9),(0,0,0),-1)
        cv2.ellipse(img,(x,y),(r//2,r//2),0,25,155,(0,0,0),max(1,r//12))
    return img
