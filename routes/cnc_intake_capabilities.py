"""Machine capabilities from Unit-1 Machinery list TR-PRD-04, Sheet1 (2).
Legacy CNC Machining is Finish Operation. No production rows are rewritten.
"""
import re
LABELS = {
 '1':'CNC Machining 1st Side', '2':'CNC Machining 2nd Side',
 '3':'CNC Machining 3rd Side', '4':'CNC Machining 4th',
 'd':'Drilling & Tapping', 'f':'Finish Operation', 'm':'Milling',
 'c':'Coller Cutting',
}
CNC = {2:'12',3:'123dfm',5:'123dfm',6:'123dfm',10:'123c',11:'123c',
 13:'123c',16:'1234c',19:'123df',20:'1234c',22:'12cfm',23:'123cf',
 24:'123cf',25:'12cfdm',26:'1234c',27:'1234dfm',28:'123cf',
 29:'123cf',31:'123dfm',32:'123dfm',33:'123cf',34:'123dfm'}
def normalized(value):
 return ' '.join(str(value or '').strip().casefold().split())
def process_label(value):
 name=normalized(value)
 aliases={'cnc machining':'Finish Operation', 'finish operation':'Finish Operation',
          }
 return aliases.get(name, value)
def capabilities(machine_no):
 match=re.fullmatch(r'(CNC|VMC)[\s-]*0*(\d+)',str(machine_no or '').strip(),re.I)
 if not match: return []
 kind,number=match.group(1).upper(),int(match.group(2))
 codes=CNC.get(number,'') if kind=='CNC' else ('dm' if number in (1,2,3,4,6) else '')
 return [LABELS[code] for code in codes]
def capability_process(process):
 name=normalized(process)
 return {'cnc machining 2st side':'CNC Machining 2nd Side','milling on cnc':'Milling'}.get(name,process_label(process))
def supports(machine_no,process):
 return normalized(capability_process(process)) in {normalized(p) for p in capabilities(machine_no)}
def present_rows(rows):
 for row in rows:
  row['machine_process']=capability_process(row.get('shop_process'))
  for key in ('current_process','shop_process'):
   if key in row: row[key]=process_label(row[key])
  material=row.get('material_readiness')
  if material and material.get('previous_process'):
   material['previous_process']=process_label(material['previous_process'])
 return rows
