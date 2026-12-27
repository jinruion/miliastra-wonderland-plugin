"""Behavior factories, independent overrides and real GIL observations for anonymous controls."""
from copy import deepcopy
import unittest

from miliastra.client.components import compile_components, revise


def blueprint(mounts='bind(COMPONENTS.one, -200)\n    bind(COMPONENTS.two, 200)'):
    return {
        'id': 'IndependentControls',
        'templates': [{'kind': 'text', 'name': 'Label'}, {'kind': 'area', 'name': 'Area'}],
        'case': {'events': [], 'asserts': [{'kind': 'log', 'contains': 'mounted'}]},
        'components': {'instances': {
            name: {'type': 'counter@1', 'controls': {'input': name+'Input', 'value': name+'Value'}}
            for name in ('one', 'two')}},
        'lua': '''
local function bind(item, x, action)
    local function create(template, name)
        local c = game.InstantiateClientUIControl(template, script.object)
        c.name = name
        c:SetAnchorMin(0.5,0.5)
        c:SetAnchorMax(0.5,0.5)
        c:SetPivot(0.5,0.5)
        c:SetSizeDelta(180,100)
        c:SetAnchoredPosition(x,0)
        c:SetActive(true)
        c:SetVisible(true)
        return c
    end
    local text = create(TEMPLATES.Label, item.controls.value)
    text.text = tostring(item.get())
    local input = create(TEMPLATES.Area, item.controls.input)
    input.raycastTarget = true
    input:AddCursorEventListener(Enum.CursorEventType.CursorClick, function()
        text.text = tostring((action or item.trigger)())
    end)
end
function OnStart()
    script.object.showCursor = true
    ''' + mounts + '''
    print("mounted")
end
''',
    }


class ComponentTests(unittest.TestCase):
    def test_factories_are_private_and_reset_preserves_other_parameters(self):
        from lua_host import lua_execute
        spec = revise(None, {'components': {
            'defaults': {'counter@1': {'step': 2}},
            'instances': {'a': {'type': 'counter@1'}, 'b': {'type': 'counter@1', 'overrides': {'initial': 7}},
                          'flag': {'type': 'toggle@1', 'overrides': {'initial': True}}},
        }})
        edited = revise(spec, {'edits': {'b': {'set': {'step': 4}}, 'flag': {'set': {'initial': False}}}})
        raw, meta = compile_components(edited, b'return COMPONENTS')
        items = lua_execute(raw)
        self.assertEqual((items.a.trigger(), items.b.trigger(), items.a.get()), (2, 11, 2))
        self.assertIs(items.flag.get(), False)
        self.assertIs(items.flag.trigger(), True)
        self.assertEqual(items.b.reset(), 7)
        self.assertEqual(items.b.trigger(), 11)  # Gameplay reset retains the authored step.
        self.assertEqual(meta['instances']['b']['parameters']['step']['source'], 'override')
        self.assertEqual(meta['instances']['b']['parameters']['step']['default_source'], 'project')
        restored = revise(edited, {'edits': {'b': {'reset': ['step']}}})
        raw, meta = compile_components(restored, b'return COMPONENTS')
        self.assertEqual(lua_execute(raw).b.trigger(), 9)
        self.assertEqual(meta['instances']['b']['parameters']['step']['source'], 'project')
        self.assertEqual(restored['instances']['b']['overrides'], {'initial': 7})
        self.assertEqual(edited['instances']['b']['overrides']['step'], 4)
        self.assertEqual(spec['instances']['flag']['overrides']['initial'], True)

    def test_custom_definition_and_hostile_string_are_data(self):
        from lua_host import lua_execute
        text = '引号 "\\\n"); error("not executable") --'
        spec = revise(None, {'components': {
            'definitions': {'tag@2': {
                'parameters': {'title': {'type': 'string', 'default': text},
                               'ratio': {'type': 'number', 'default': 0.25, 'min': 0, 'max': 1}},
                'lua': 'return {title = params.title, ratio = params.ratio}'}},
            'instances': {'first': {'type': 'tag@2'}},
        }})
        spec = revise(spec, {'edits': {'next': {'add': {'type': 'tag@2', 'overrides': {'ratio': 0.7}}}}})
        items = lua_execute(compile_components(spec, b'return COMPONENTS')[0])
        self.assertEqual((items.first.title, items.first.ratio, items.next.ratio), (text, 0.25, 0.7))

    def test_invalid_parameters_and_conflicting_operations_are_atomic(self):
        spec = revise(None, blueprint())
        original = deepcopy(spec)
        for edit in [{'absent': {'set': {'step': 2}}}, {'two': {'set': {'unexpected': 0}}},
                     {'two': {'reset': ['initial']}}, {'two': {'set': {'step': 7}, 'reset': ['step']}},
                     {'two': {'add': {'type': 'counter@1'}}}, {'new': {'add': {'type': 'counter@2'}}},
                     {'extra': {'add': {'type': 'toggle@1', 'controls': {'hit': 'twoInput'}}}},
                     *({'two': {'set': {'step': value}}} for value in (True, 1.5, 0, '2', None, 2**54))]:
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                compile_components(revise(spec, {'edits': edit}), b'')
            self.assertEqual(spec, original)


if __name__ == '__main__':
    unittest.main()
