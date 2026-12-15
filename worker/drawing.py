"""Headless first-angle sheets for the worker's three built-in parametric models."""

from datetime import date
import math
from pathlib import Path
import sys
import xml.etree.ElementTree as ET


TEMPLATES = Path('/usr/share/freecad/Mod/TechDraw/Templates')
# FreeCAD 0.20 ISO7200TD templates: frame left, top, right, top of title block (mm).
FRAMES = {'A4': (10, 20, 287, 162), 'A3': (20, 10, 410, 227)}
TITLES = {'Box': 'Bloc', 'Cylinder': 'Cylindre', 'Plate': 'Plaque percée'}
ET.register_namespace('', 'http://www.w3.org/2000/svg')


def layout(size, bounds):
    left, top, right, bottom = FRAMES[size]
    length, width, height = bounds
    iso_width = (length + width) / math.sqrt(2)
    iso_height = (length + width + 2 * height) / math.sqrt(6)
    column = max(width, iso_width)
    row = max(width, iso_height)
    fit = min((right-left-60)/(column+length), (bottom-top-56)/(height+row))
    scale = next(s for s in (50, 20, 10, 5, 2, 1, .5, .2, .1, .05, .02, .01) if s <= fit)
    gap_x = (right-left-(column+length)*scale-60)/2
    gap_y = (bottom-top-(height+row)*scale-56)/2
    x1, x2 = left+7+gap_x+column*scale/2, right-27-gap_x-length*scale/2
    y1, y2 = top+7+gap_y+height*scale/2, bottom-14-gap_y-row*scale/2
    return scale, [(x1,y1), (x2,y1), (x2,y2), (x1,y2)]


def projections(shape):
    import FreeCAD as app
    import TechDraw

    v = app.Vector
    for azimuth, elevation in [(-90,-90), (0,-90), (0,0), (-45,-math.degrees(math.acos(1/math.sqrt(3))))]:
        centered = shape.copy()
        centered.translate(-shape.BoundBox.Center)
        centered.rotate(v(), v(0,0,1), azimuth)
        centered.rotate(v(), v(1,0,0), elevation)
        # TechDraw returns an SVG fragment, sometimes with separate groups for curved edges.
        fragment = TechDraw.projectToSVG(centered, v(0,0,1))
        group = ET.fromstring(f'<g>{fragment}</g>')
        for element in group.iter():
            element.attrib.pop('id', None)
        yield group


def annotate(sheet, kind, bounds, positions, scale, blank):
    length, width, height = bounds
    x, y = positions[2]
    half_x, half_y = length*scale/2, width*scale/2
    notes = ET.SubElement(sheet, 'g', **{'font-family':'DejaVu Sans', 'font-size':'3.3', 'text-anchor':'middle'})

    def label(x, y, text):
        ET.SubElement(notes, 'text', x=str(x), y=str(y)).text = text

    def dimension(x, y, value, angle, prefix=''):
        span = value*scale
        group = ET.SubElement(notes, 'g', transform=f'translate({x},{y}) rotate({angle})')
        ET.SubElement(group, 'path', d=f'M0 0H{span} M0 -2V8 M{span} -2V8',
                      stroke='black', fill='none', **{'stroke-width':'0.22'})
        arrow = min(3, span/3)
        ET.SubElement(group, 'path', d=f'M0 0l{arrow} -.5v1z M{span} 0l-{arrow} -.5v1z')
        text = f'{prefix}{value:.9g}'
        center = span/2 if span > len(text)*2.5 else span+3+len(text)*1.2
        ET.SubElement(group, 'text', x=str(center), y='-1.3').text = text

    dimension(x-half_x, y-half_y-10, length, 0, 'Ø' if kind == 'Cylinder' else '')
    if kind != 'Cylinder':
        dimension(x-half_x-10, y+half_y, width, -90)
    dimension(x+half_x+10, positions[1][1]-height*scale/2, height, 90)
    for (cx, cy), title, span in zip(positions, ['Droite','Face','Dessus','Isométrique'],
                                     [height,height,width,(length+width+2*height)/math.sqrt(6)]):
        label(cx, cy+span*scale/2+7, title)
    if kind == 'Plate':
        diameter, dx, dy = blank.HoleDiameter.Value, blank.OffsetX.Value, blank.OffsetY.Value
        for sx in (-1, 1):
            for sy in (-1, 1):
                cx, cy = x+sx*(half_x-dx*scale), y+sy*(half_y-dy*scale)
                radius = diameter*scale/2+1.5
                ET.SubElement(notes, 'path', d=f'M{cx-radius} {cy}h{2*radius} M{cx} {cy-radius}v{2*radius}',
                              stroke='black', **{'stroke-width':'0.18','stroke-dasharray':'4 0.6 1 0.6'})
        sheet_width = float(sheet.get('viewBox').split()[2])
        label(sheet_width*0.65, y+half_y+12, f'4 × Ø{diameter:.9g} traversants · axes à {dx:.9g} / {dy:.9g} mm des bords X / Y')


def render(model, output, revision):
    import FreeCAD as app
    import Part
    import TechDraw

    doc = app.openDocument(str(model.resolve()))
    try:
        part = next(doc.getObject(name) for name in TITLES if doc.getObject(name) is not None)
        box = part.Shape.BoundBox
        bounds = (box.XLength, box.YLength, box.ZLength)
        groups = list(projections(part.Shape))
        for size in FRAMES:
            path = TEMPLATES / f'{size}_Landscape_ISO7200TD.svg'
            if not path.is_file():
                continue
            scale, positions = layout(size, bounds)
            template = doc.addObject('TechDraw::DrawSVGTemplate', 'Sheet' + size)
            template.Template = str(path)
            doc.recompute()
            fields = dict.fromkeys(template.EditableTexts, '')
            fields.update({'AUTHOR_NAME':'Yann Challet', 'DRAWING_TITLE':TITLES[part.Name],
                           'FC-SI':size, 'FC-SH':'1/1', 'FC-DATE':date.today().strftime('%d/%m/%Y'),
                           'FC-SC': f'{scale:g}:1' if scale >= 1 else f'1:{1/scale:g}',
                           'FC-REV':str(revision), 'PN':'—', 'DN':'—', 'SI-1':'Dimensions en mm',
                           'FreeCAD_DRAWING':'Projection européenne'})
            fields['SI-3' if size == 'A4' else 'SI-4'] = 'AVANT-PROJET — NON VALIDÉ'
            template.EditableTexts = fields
            doc.recompute()
            sheet = ET.parse(template.PageResult).getroot()
            for (x,y), group in zip(positions, groups):
                for layer in group:
                    layer.set('stroke-width', str(.45/scale))
                ET.SubElement(sheet, 'g', transform=f'translate({x},{y}) scale({scale})').append(group)
            annotate(sheet, part.Name, bounds, positions, scale, doc.getObject('Blank'))
            svg = ET.tostring(sheet, encoding='utf-8')
            (output / f'{size}.svg').write_bytes(svg)
            try:
                import cairosvg
                pdf = cairosvg.svg2pdf(bytestring=svg)
            except (ImportError, OSError):
                continue
            (output / f'{size}.pdf').write_bytes(pdf)
    finally:
        app.closeDocument(doc.Name)


if __name__ == '__main__':
    render(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]))
