"""Cross-check the editable preview, hierarchy and authoring round trip."""
import json
import math
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

from level_authoring import initial_level
from miliastra.native.model_gia import add_elements_to_gil, comparable, decode, encode, normalize
from miliastra.native.studio import build, layered_glb, quaternion
from model_preview import _rotate, tinted
from scene_authoring import editable_spec


def sample():
    return normalize({'schema': 1, 'elements': [
        {'key': 'one', 'name': '塔</script>', 'separate_coplanar': False, 'parts': [
            dict(shape='cube', name='塔尖', position_m=[1, 2, 3], rotation_deg=[31, 17, -42],
                 solid=False, color='#4080F0', opacity=56, blend='multiply'),
            dict(shape='cube', name='塔底', scale=[4, 1, 4])]},
        {'key': 'two', 'parts': [dict(shape='cube', solid=False)]}]})


class StudioTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node.js required')
    def test_pick_nearest_visible_mesh_and_inside_after_nonuniform_scale(self):
        from model_web import RUNTIME
        script = """
const fs=require('node:fs'),vm=require('node:vm');
const T=vm.runInThisContext(fs.readFileSync(process.argv[1],'utf8')+'\\nMiliastraViewer');
const page=fs.readFileSync(process.argv[2],'utf8');
const pick=page.slice(page.indexOf('function pick(event)'),page.indexOf('let down;'));
const camera=new T.PerspectiveCamera(45,1,.01,100);
const renderer={domElement:{getBoundingClientRect:()=>({left:0,top:0,width:100,height:100})}};
const data=fs.readFileSync(0);
new T.GLTFLoader().parse(data.buffer.slice(data.byteOffset,data.byteOffset+data.length),'',g=>{
  const objects=[g.scene.children[0].children], [far,near]=objects[0];
  far.position.set(0,0,-4);near.position.set(0,0,0);near.scale.set(2,.5,1.25);
  near.rotation.set(.1,.6,-.2);g.scene.updateMatrixWorld(true);
  const select=new Function('T','camera','renderer','objects','group','form','el',
      'let index;'+pick+';return e=>{index=-1;pick(e);return index}')(T,camera,renderer,objects,0,()=>{},()=>({}));
  function center(z){camera.position.z=z;camera.updateMatrixWorld();return select({clientX:50,clientY:50})}
  const hits=[center(6),center(0)];near.visible=false;hits.push(center(6));
  far.position.x=25;g.scene.updateMatrixWorld(true);hits.push(center(6));
  console.log(JSON.stringify(hits));
},err=>{throw err});
"""
        result = subprocess.run([shutil.which('node'), '-e', script, str(RUNTIME / 'viewer.min.js'),
                                 str(Path(__file__).parent / 'miliastra/native/studio.html')],
                                input=layered_glb(sample(), {}), stdout=subprocess.PIPE, timeout=20, check=True)
        self.assertEqual(json.loads(result.stdout), [1, 1, 0, -1])

    def test_bound_edits_preserve_unselected_records_and_refuse_stale_input(self):
        from level_inventory import container, fields, unique, vals
        from miliastra.native.changes import protected_bytes
        from miliastra.native.studio_gil import binding, save
        from scene_authoring import _gil_elements

        raw, ids = add_elements_to_gil(initial_level('测试'), sample())
        original = _gil_elements(raw, ids['one'])
        request = dict(binding(raw, original, ids['one']), model=editable_spec(original))
        group = request['model']['elements'][0]
        group['template'] = ids['one']
        for part, ident in zip(group['parts'], request['ids'][0]['parts']):
            part['decoration'] = ident
        group['host_solid'] = False
        clear, tint = group['parts']
        for field in ('color', 'blend', 'opacity'):
            clear.pop(field)
        clear.update(solid=True, rotation_deg=[0, 10, 0], scale=[2, 1, 3])
        tint.update(position_m=[1.5, 0, 3], color='#000000', opacity=0, blend='multiply', solid=False)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, edits, out = root/'a.gil', root/'changes.json', root/'out'
            source.write_bytes(raw)
            edits.write_text(json.dumps(request))
            save(source, edits, out)
            saved = (out/'level.gil').read_bytes()
            self.assertTrue(protected_bytes(raw, saved, [4, 27])['unchanged'])
            for section in (4, 27):
                def last(data):
                    return vals(fields(unique(container(data)[1], section)), 1)[-1]
                self.assertEqual(last(raw), last(saved))
            self.assertEqual(source.read_bytes(), raw)
            after = _gil_elements(saved, ids['one'])[0]
            self.assertFalse(after['host_solid'])
            self.assertEqual(after['parts'][1]['colour'], dict(rgb=0, opacity=0, blend='multiply'))
            self.assertIsNone(after['parts'][0]['colour'])
            with self.assertRaisesRegex(ValueError, '指纹'):
                save(out/'level.gil', edits, root/'stale')
            group['parts'].reverse()
            edits.write_text(json.dumps(request))
            with self.assertRaisesRegex(ValueError, '绑定'):
                save(source, edits, root/'reordered')
            request['ids'][0]['parts'].reverse()
            edits.write_text(json.dumps(request))
            with self.assertRaisesRegex(ValueError, '编号'):
                save(source, edits, root/'wrong')
            self.assertFalse((root/'wrong').exists())

    def test_geometry_sharing(self):
        elements = sample()
        data = layered_glb(elements, {})
        self.assertEqual(struct.unpack_from('<III', data), (0x46546c67, 2, len(data)))
        doc = json.loads(data[20:20+struct.unpack_from('<I', data, 12)[0]])
        self.assertEqual(len(doc['accessors']), 1)
        self.assertEqual(len(doc['materials']), 2)
        self.assertEqual(doc['scenes'][0]['nodes'], [0, 3])
        self.assertEqual(doc['nodes'][0]['children'], [1, 2])
        self.assertEqual(doc['nodes'][1]['translation'], [1, 2, -3])
        self.assertFalse(doc['nodes'][1]['extras']['solid'])
        self.assertEqual(doc['nodes'][2]['mesh'], doc['nodes'][4]['mesh'])
        self.assertEqual(tinted([90, 180, 90], dict(opacity=100, rgb=0xff00ff, blend='multiply')), (90, 0, 90))
        self.assertEqual(tinted([90, 180, 90], dict(opacity=0, rgb=0xff00ff, blend='cover')), (90, 180, 90))

    def test_rotation(self):
        rot = [31, 17, -42]
        x, y, z, w = quaternion(rot)
        self.assertAlmostEqual(math.hypot(x, y, z, w), 1)
        for vec, got in [
            ([1, 0, 0], [1-2*(y*y+z*z), 2*(x*y+w*z), 2*(x*z-w*y)]),
            ([0, 1, 0], [2*(x*y-w*z), 1-2*(x*x+z*z), 2*(y*z+w*x)]),
            ([0, 0, -1], [2*(x*z+w*y), 2*(y*z-w*x), 1-2*(x*x+y*y)])]:
            a, b, c = _rotate(vec, rot)
            for actual, expected in zip(got, [a, b, -c]):
                self.assertAlmostEqual(actual, expected)

    def test_rebuild_inputs(self):
        elements = sample()
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            gil, ids = add_elements_to_gil(initial_level('测试'), elements)
            for ext, data in [('gia', encode(elements)), ('json', json.dumps(editable_spec(elements)).encode()),
                              ('gil', gil)]:
                path, out = tmp / ('input.'+ext), tmp / ext
                path.write_bytes(data)
                build(path, out, ids['one'] if ext == 'gil' else None)
                page = (out/'studio.html').read_text(encoding='utf8')
                self.assertNotIn('塔</script>', page)
                self.assertNotIn('__INPUT__', page)
                self.assertTrue((out/'model.glb').read_bytes().startswith(b'glTF'))
                rebuilt = normalize(json.loads((out/'model.json').read_bytes()))
                expected = elements[:1] if ext == 'gil' else elements
                self.assertEqual(comparable(decode(encode(rebuilt))), comparable(expected))
                self.assertEqual(data, path.read_bytes())
