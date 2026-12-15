"""Standalone FreeCAD 0.20.2 / CairoSVG proof: native A4 sheet and vector exports."""

from datetime import date
import math
import os
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

import FreeCAD as App
import Part
import TechDraw
import cairosvg


TEMPLATE = Path('/usr/share/freecad/Mod/TechDraw/Templates/A4_Landscape_ISO7200TD.svg')
SVG = 'http://www.w3.org/2000/svg'
ET.register_namespace('', SVG)
V = App.Vector
FIELDS = {
    'AUTHOR_NAME': 'Yann Challet', 'DRAWING_TITLE': 'Plaque de fixation',
    'FC-DATE': date.today().strftime('%d/%m/%Y'), 'FC-REV': 'A',
    'FC-SH': '1/1', 'FC-SI': 'A4', 'FC-SC': '1:1', 'PN': 'PL-001', 'DN': 'PL-001-A4',
    'SI-1': 'Dimensions en mm', 'FreeCAD_DRAWING': 'Projection européenne',
    'SI-3': 'ESSAI — NON VALIDÉ POUR FABRICATION',
}
# Positions in mm from top left. In first-angle projection the right view is on the left.
VIEWS = [
    ('Droite', 68, 43, -90, -90), ('Face', 200, 43, 0, -90),
    ('Dessus', 200, 111, 0, 0), ('Isométrique', 72, 113, -45, -math.degrees(math.acos(1/math.sqrt(3)))),
]


def native_sheet(output):
    doc = App.newDocument('Essai')
    part = doc.addObject('Part::Feature', 'Plate')
    shape = Part.makeBox(100, 60, 10)
    for x in (10, 90):
        for y in (10, 50):
            shape = shape.cut(Part.makeCylinder(4, 10, V(x, y, 0)))
    part.Shape = shape
    page = doc.addObject('TechDraw::DrawPage', 'Page')
    template = doc.addObject('TechDraw::DrawSVGTemplate', 'Template')
    template.Template = str(TEMPLATE)
    page.Template = template
    doc.recompute()
    template.EditableTexts = FIELDS.copy()
    rotations = []
    for label, x, y, azimuth, elevation in VIEWS:
        rotation = App.Rotation(V(1, 0, 0), elevation).multiply(App.Rotation(V(0, 0, 1), azimuth))
        rotations.append(rotation)
        view = doc.addObject('TechDraw::DrawViewPart', 'Projection')
        view.Label = label
        view.Source = [part]
        view.Direction = rotation.inverted().multVec(V(0, 0, 1))
        view.XDirection = rotation.inverted().multVec(V(1, 0, 0))
        view.HardHidden = label in ('Face', 'Droite')
        page.addView(view)
        view.X, view.Y = x, 210-y
    doc.recompute()
    doc.recompute()
    filename = str(output / 'plaque.FCStd')
    doc.saveAs(filename)
    App.closeDocument(doc.Name)
    doc = App.openDocument(filename)
    doc.recompute()
    assert doc.Template.EditableTexts == FIELDS
    assert len(doc.Page.Views) == 4
    for view in doc.Page.Views:
        assert view.isValid() and len(view.getVisibleEdges()) > 0, view.Label
        print(view.Label, len(view.getVisibleEdges()), 'visible edges')
    return doc, rotations


def export_sheet(doc, rotations, output):
    sheet = ET.parse(doc.Template.PageResult).getroot()
    text = ''.join(sheet.itertext())
    for value in FIELDS.values():
        assert value in text, value
    shape = doc.Plate.Shape
    for (label, x, y, _, _), rotation in zip(VIEWS, rotations):
        centered = shape.copy()
        centered.Placement = App.Placement(rotation.multVec(-shape.BoundBox.Center), rotation)
        projection = ET.fromstring(TechDraw.projectToSVG(centered, V(0, 0, 1)))
        for element in projection.iter():
            element.attrib.pop('id', None)
        projection.set('stroke-width', '0.5')
        group = ET.SubElement(sheet, 'g', transform=f'translate({x},{y})')
        group.append(projection)
        if label == 'Dessus':
            holes = projection.findall('.//circle')
            assert len(holes) == 4 and all(float(h.get('r')) == 4 for h in holes)
            for hole in holes:
                cx, cy = float(hole.get('cx')), -float(hole.get('cy'))
                ET.SubElement(group, 'path', d=f'M{cx-6} {cy}h12 M{cx} {cy-6}v12', stroke='black',
                              **{'stroke-width':'0.18','stroke-dasharray':'5 0.5 1 0.5 5'})
    # Sample annotations for this specific plate, not native associative dimensions.
    notes = ET.SubElement(sheet, 'g', **{'font-family':'DejaVu Sans','font-size':'3.5','text-anchor':'middle'})
    def line(path):
        ET.SubElement(notes, 'path', d=path, stroke='black', fill='none', **{'stroke-width':'0.22'})
    def dimension(x, y, length, offset, angle):
        group = ET.SubElement(notes, 'g', transform=f'translate({x},{y}) rotate({angle})')
        ET.SubElement(group, 'path', d=f'M0 0H{length} M0 -2V{offset} M{length} -2V{offset}',
                      stroke='black', fill='none', **{'stroke-width':'0.22'})
        ET.SubElement(group, 'path', d=f'M0 0l3 -.55v1.1z M{length} 0l-3 -.55v1.1z')
        ET.SubElement(group, 'text', x=str(length/2), y='-1.3').text = f'{length:g}'
    box = shape.BoundBox
    dimension(150, 68, box.XLength, 11, 0)
    dimension(137, 141, box.YLength, 11, -90)
    dimension(263, 38, box.ZLength, 11, 90)
    line('M243 88L257 74H280')
    ET.SubElement(notes,'path',d='M242.83 88.17l1.8 -2.6 .8 .8z')
    ET.SubElement(notes,'text',x='268',y='72.5').text = f'{len(holes)} × Ø{2*float(holes[0].get("r")):g}'
    for x, y, label in [(68,55,'Droite'), (200,55,'Face'), (200,151,'Dessus'), (72,155,'Isométrique')]:
        ET.SubElement(notes, 'text', x=str(x), y=str(y)).text = label
    svg = ET.tostring(sheet, encoding='utf-8')
    (output / 'plaque.svg').write_bytes(svg)
    cairosvg.svg2pdf(bytestring=svg, write_to=str(output / 'plaque.pdf'))
    cairosvg.svg2png(bytestring=svg, write_to=str(output / 'plaque.png'), output_width=1188, background_color='white')


if __name__ == '__main__':
    assert not App.GuiUp and not os.getenv('DISPLAY') and not os.getenv('WAYLAND_DISPLAY')
    destination = Path(sys.argv[1])
    destination.mkdir(exist_ok=True)
    document, rotations = native_sheet(destination)
    export_sheet(document, rotations, destination)
    print('FreeCAD', App.Version()[:3], 'GuiUp', App.GuiUp, 'verified', len(FIELDS), 'fields')
