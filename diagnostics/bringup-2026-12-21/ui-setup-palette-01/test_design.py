"""Tests for signed, resource-only setup colors and the unmodified VM82 control."""
import json
from pathlib import Path
import re
import subprocess
from unittest import TestCase, main
from xml.etree import ElementTree as ET
import zipfile
from design import HERE, NS, COLORS, SPECS, ratio, accent, ink, paper, quiet, dark, surface, copper
from build import run, sha, SIGNER
import check_frames as frames

class Setup(TestCase):
    root=HERE/'signed'

    def test_scope(self):
        manifest=json.loads((self.root/'manifest.json').read_bytes())['files']
        self.assertEqual(set(manifest),{'BloodRoseGoogle.apk','BloodRoseMoto.apk'})
        keys=set()
        for short,(package,_) in SPECS.items():
            p=self.root/('BloodRose'+short+'.apk')
            self.assertEqual(sha(p),manifest[p.name])
            tree=ET.parse(self.root/'source'/short/'AndroidManifest.xml')
            self.assertEqual(tree.getroot().get('package'),'com.bloodrose.wizard.'+short.lower())
            self.assertEqual([tag.tag for tag in tree.getroot()],['overlay','application'])
            self.assertEqual(tree.find('application').get('{'+NS+'}hasCode'),'false')
            self.assertEqual(tree.find('overlay').get('{'+NS+'}targetPackage'),package)
            with zipfile.ZipFile(p) as z:
                self.assertIsNone(z.testzip())
                self.assertFalse([n for n in z.namelist() if n.endswith(('.dex','.so','.pem','.pk8'))])
            verified=run('java','-jar',SIGNER,'verify','--verbose','--min-sdk-version','24','--print-certs',p)
            self.assertRegex(verified,r'Verified using v2 .*: true')
            self.assertRegex(verified,r'Verified using v3 .*: true')
            keys.add(re.search('certificate SHA-256 digest: ([a-f0-9]+)',verified)[1])
        self.assertEqual(len(keys),1)

    def test_artwork(self):
        for short,stop in [('Google','color/bloodrose_halo'),('Moto','drawable/welcome_bg_0')]:
            root=self.root/'source'/short/'res'
            background=ET.parse(root/'drawable/welcome_bg.xml')
            self.assertEqual(background.find('path').get('{'+NS+'}fillColor'),'@'+stop)
            gradient=ET.parse(root/(stop+'.xml'))
            stops=[tag.get('{'+NS+'}color') for tag in gradient.findall('item')]
            self.assertEqual(stops,COLORS[8::-1])
            positions=[float(tag.get('{'+NS+'}offset')) for tag in gradient.findall('item')]
            self.assertEqual(positions, sorted(set(positions)))
            self.assertEqual((positions[0],positions[-1]),(0.,1.))
            self.assertTrue(all(ratio(paper,s)>7 for s in stops))

    def test_day_night(self):
        for short in SPECS:
            root=self.root/'source'/short/'res'
            found=set()
            values={}
            for entry in root.glob('values*/theme.xml'):
                tree=ET.parse(entry)
                for item in tree.findall('color'):
                    self.assertIn(item.text,COLORS)
                    found.add(item.text)
                    k=item.get('name')
                    self.assertEqual(values.setdefault(k,item.text),item.text)
            self.assertEqual(set(COLORS),found|set(COLORS[:9]))
            for mode in ('light','dark'):
                self.assertGreater(ratio(values['sud_glif_v3_text_color_'+mode],
                                   values['sud_glif_background_color_'+mode]),7)
            self.assertGreaterEqual(ratio(quiet,surface),4.5)
            self.assertGreaterEqual(ratio(accent,dark),4.5)
            if short=='Google':
                self.assertEqual(values['welcome_start_button_bg_color'],accent)
                self.assertEqual(values['welcome_title_text_color'],paper)
                self.assertEqual(values['setup_compat_footer_primary_button_text_color'],ink)
                self.assertGreaterEqual(ratio(ink,accent),7)
                self.assertEqual(len(values),81)
            else:
                self.assertEqual(len(values),124)

    def test_control(self):
        f=frames.inspect(frames.read(frames.BASE/'window-complete-145.ppm'))
        self.assertTrue(f['checks']['yellow_button'] and f['checks']['blue_gradient'])
        self.assertFalse(f['main_palette_visible'])
        f=frames.inspect(frames.read(frames.BASE/'window-complete-300.ppm'))
        self.assertTrue(f['checks']['light_dialog'])
        self.assertFalse(f['main_palette_visible'])

if __name__=='__main__':
    main()

