"""Rebuild offline Lucide assets using CairoSVG and Pillow."""
from pathlib import Path
from cairosvg import svg2png
from PIL import Image
root=Path(__file__).resolve().parent/'assets'
d=root/'studio'
for f in d.glob('*.svg'):
    if f.stem in ['tags','feather','aperture','panels-top-left','arrow-up-right','logo']:continue
    color='#102839' if f.stem in ['play','save'] else '#84E6D2' if f.stem in ['palette','terminal','workflow'] else '#DBE6FF'
    svg2png(bytestring=f.read_text().replace('currentColor',color).encode(),write_to=str(f.with_suffix('.png')),output_width=18,output_height=18)
image=Image.open(d/'anima.png').convert('RGBA')
for n,path in [(256,root/'icon.png'),(56,d/'brand.png')]:
    image.resize((n,n),Image.Resampling.LANCZOS).save(path)
image.save(root/'icon.ico',sizes=[(k,k) for k in (16,24,32,48,64,96,128,256)])
