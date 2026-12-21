"""Read only. Inventory explicit text colors in Motorola wizard layouts.
Static colors cannot account for runtime changes. Never infer an active screen.
"""
from pathlib import Path
import re,json,sys
from hashlib import sha256
from build_sim import xml,B,MOTO,ctrl,need,pin,HERE,SIGN,SIM
LAYOUTS=(SIM,'activity_privacy','activity_privacy_control','activity_privacy_control_in_settting',
         'content_moto_services','moto_finish_layout','moto_navigation_layout','moto_theme_layout','privacy_and_update')
def parse(data):
    # Keep direct view attributes only. Do not inherit IDs from child views.
    for part in re.split(r'\n *E: ',data)[1:]:
        yield dict(re.findall(r':([a-zA-Z0-9_]+)\(0x[0-9a-f]+\)=([^\s]+)',part))
def inspect():
    pin(MOTO,B.SPECS['Moto'][1])
    pin(SIGN/'verification.json','33598053cd814d904b58417fd49fc499a977de8d5375599b6334f13e28618067')
    meta=json.loads((SIGN/'verification.json').read_bytes())['overlays']['Moto']
    pin(SIGN/'BloodRoseMoto.apk',meta['sha256'])
    table=ctrl.entries(B.run('aapt2','dump','resources',MOTO))
    names={'@'+v.split()[0]:'@'+k for k,v in table.items()}
    def resolve(value):
        value=names.get(value,value)
        if value.startswith('@color/'):
            key=value.split('/')[1]
            if key in meta['colors']:
                return dict(source=value,kind='resource_overlay',rgb=meta['colors'][key])
            variants=re.findall(r'^      \(\) #ff([a-f0-9]{6})$',table[value[1:]],re.MULTILINE)
            if len(variants)==1:
                return dict(source=value,kind='donor_default',rgb='#'+variants[0].upper())
        if value.startswith('#ff') and len(value)==9:
            return dict(source=value,kind='literal',rgb='#'+value[3:].upper())
        return dict(source=value,kind='unresolved')
    sources={}
    for n in ('button_bg','button_bg_stay','button_cancel_bg','moto_button_bg_enable','moto_button_bg_disable'):
        src=xml(MOTO,'res/drawable/'+n+'.xml')
        colors=[]
        for part in re.split(r'\n *E: solid ',src)[1:]:
            first=part.split('E: ',1)[0]
            match=re.search(r':color\(0x[0-9a-f]+\)=([^\s]+)',first)
            if match:colors.append(resolve(match[1]))
        need(colors,'No button colors '+n)
        sources['@drawable/'+n]=colors
    pages={}
    for n in LAYOUTS:
        views=[]
        for attrs in parse(xml(MOTO,'res/layout/'+n+'.xml')):
            if 'textColor' not in attrs:continue
            text=resolve(attrs['textColor'])
            vid=names.get(attrs.get('id',''))
            bg=names.get(attrs.get('background',''))
            view=dict(view=vid,text=text)
            if bg:view.update(background=bg)
            views.append(view)
        pages[n]=dict(original_texts=views,layout_replaced=(n==SIM))
    targets=[n for n,vs in pages.items() if any(v['text']['source']=='#ff000000' for v in vs['original_texts'])]
    need(targets==[SIM] and len(pages)==9,'Unexpected hardcoded black locations')
    need(all(len(v['original_texts'])>0 for v in pages.values()),'Expected nine layout inventories')
    return dict(scope='Static donor defaults compared with the #31g overlay. Not proof of rendering.',
        apk_sha256=meta['donor_sha256'],overlay_sha256=meta['sha256'],pages=pages,
        button_solid_colors_in_xml_order=sources,
        literal_black_before=targets,remaining_layouts_to_watch=['moto_navigation_layout','moto_theme_layout',
        'activity_privacy','privacy_and_update','content_moto_services','moto_finish_layout'])
if __name__=='__main__':
    need(sys.argv[1:] in ([],['--save']),'Unsupported argument')
    row=inspect()
    data=(json.dumps(row,indent=2)+'\n').encode('ascii')
    target=HERE/'static-layouts.json'
    if target.exists():need(target.read_bytes()==data,'Different report')
    elif len(sys.argv)>1:
        with target.open('xb') as out:out.write(data)
    print(sha256(data).hexdigest(),len(row['pages']),row['literal_black_before'])
