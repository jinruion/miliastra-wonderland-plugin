"""What a player has on the screen: the controls of the layout and the script that draws its own."""
from level_inventory import fields, vals
from miliastra.native.core import get
from miliastra.client.ui_tree import kind_of as kind_of_control
from miliastra.native.readback import CONTROL
from miliastra.play.book import RAW, numbers
from miliastra.play.interaction import Credential
from miliastra.play.values import Fault

CLOSED, OPEN, HIDDEN = 1900, 1901, 1902
OPENS = 1767268800                    # noon of a day in 2026, as for the graphs
PRESSED, CHOSEN, PAGE = 316, 633, 826
BY_PLAYER, TIMED_OUT, CALLED_OFF, BY_GRAPH = 3500, 3501, 3504, 3505
BUTTONS = ('button', 'custom_button', 'item_button', 'custom_switch', 'switch', 'toggle')
CANVAS = (1600, 900)


def _button_box(control):
    """The PC frame in canvas coordinates, clipped to the screen. Groups made here have no transform."""
    place = control['row'].get('place', {})
    if place.get('rotation_deg'):
        return None
    axes = []
    for i, extent in enumerate(CANVAS):
        anchor = place.get('anchor', (.5, .5))[i]
        stretch = (place.get('anchor_to', (.5, .5))[i] - anchor) * extent
        pivot = place.get('pivot', (.5, .5))[i]
        at = extent * anchor + stretch * pivot + place.get('position_px', (0, 0))[i]
        size = (stretch + place.get('size_px', (0, 0))[i]) * place.get('scale', (1, 1))[i]
        low, high = sorted((at - pivot * size, at + (1 - pivot) * size))
        axes.append((max(0, low), min(extent, high)))
    return axes


def _listens(event, group, ident):
    """Rule out a missing listener or a chain of generated ID tests that all skip this button.

    Handwritten graphs with other expressions must run to find out what happens.
    """
    todo, seen = list(event.flows.get(0, ())), set()
    while todo:
        site, _ = todo.pop()
        if site in seen:
            continue
        seen.add(site)
        test = site.args[0][0] if site.name == '双分支' and site.args else None
        if not test or test.name != '是否相等' or len(test.args) != 2:
            return True
        (source, pin), (other, expected) = test.args
        if source is not event or pin not in (2, 3) or other is not None:
            return True
        todo.extend(site.flows.get(0 if (group if pin == 2 else ident) == expected else 1, ()))
    return False


class Held(dict):
    """A control. A level may have thousands, so most of one is read only when somebody looks at it."""

    def __init__(self, ident, record):
        super().__init__(kind=CONTROL.kind(record)[1])
        self.ident, self.record = ident, record
        self['in'], self['layout'] = get(record, 504, 0) or 0, isinstance(self['kind'], list)

    def __missing__(self, key):
        if key == 'row':
            found = CONTROL.read(self.record, RAW)
        elif key == 'name':
            found = CONTROL.name.read(self.record, RAW) or str(self.ident)
        elif key == 'hidden':
            found = bool(CONTROL.hidden.read(self.record, RAW))
        elif key == 'text':
            found = self['row'].get('text') or ''
        else:
            raise KeyError(key)
        self[key] = found
        return found


def controls(book):
    """Every control of the level, those in layouts and those in the library."""
    if not hasattr(book, 'controls'):
        book.controls = {}
        for ident, record in book.records.tables['control']:
            book.controls[ident] = Held(ident, record)
        for ident, record in book.records.tables['control']:
            order = numbers(get(record, 503, default=b''))
            for k, one in enumerate(order):
                if one in book.controls:
                    book.controls[one]['order'] = k
            if book.controls[ident]['kind'] == 'client_layer':          # a layer shows one tree of the controls scripts draw with
                for part in vals(fields(record), 505):
                    shown = get(get(get(part, 503, default=b''), 73, default=b''), 501, 0)
                    if get(part, 502, 0) == 82 and shown in book.controls:
                        book.controls[shown]['in'] = ident
        for ident, row in sorted(book.controls.items(), key=lambda one: one[1].get('order', 0)):
            if row['in'] in book.controls:
                book.controls[row['in']].setdefault('holds', []).append(ident)
    return book.controls


def described(held, ident, scripts=None):
    """A control as the runtime of the scripts takes it, with those inside it. SCRIPTS: those bound to each control, for
    a template, which starts them on each copy it makes."""
    row = held[ident]
    given, place = row['row'], row['row'].get('place') or {}
    kind = str(row['kind']).removeprefix('client_') if not row['layout'] else kind_of_control(row.record)     # a grid, key hint or animation the layouts do not have
    found = {'authoringId': ident, 'name': row['name'], 'kind': kind, 'active': not row['hidden']}
    for key, names in (('position_px', ('anchoredPositionX', 'anchoredPositionY')), ('size_px', ('sizeDeltaX', 'sizeDeltaY')), ('anchor', ('anchorMinX', 'anchorMinY')),
                       ('anchor_to', ('anchorMaxX', 'anchorMaxY')), ('pivot', ('pivotX', 'pivotY')), ('scale', ('localScaleX', 'localScaleY'))):
        if key in place:
            found.update(zip(names, place[key]))
    if row['text']:
        found['text'] = row['text']
    if isinstance(given.get('image'), int):
        found.update(imageId=given['image'], imageSource='StaticReference')
    if scripts and scripts.get(ident):
        found['scripts'] = scripts[ident]
    children = [described(held, one, scripts) for one in row.get('holds', ())]
    return {**found, 'children': children} if children else found


class Choice:
    """A 卡牌选择器 that is up."""

    def __init__(self, index, results, shown, least, most, usual):
        self.index, self.results, self.shown, self.least, self.most, self.usual, self.tick = index, results, shown, least, most, usual, None


class Screen:
    def __init__(self, world, player, scripts=True, device='KeyboardAndMouse'):
        self.world, self.player, self.controls, self.device = world, player, controls(world.book), device
        self.state, self.added, self.cards, self.pages, self.shop, self.host, self.time = {}, set(), [], {}, None, None, world.now
        self.deaf, self.heard = set(), set()     # controls that wait for clicks while there is no pointer, and those that get them
        self.unfit = set()                       # controls whose text did not fit when last looked
        self.cooldowns, self.button_checks, self.key_conflicts = {}, {}, set()
        self.native = [i for i, row in self.controls.items() if row['kind'] in BUTTONS]
        self.text = None                     # what the scripts write, as long as nothing happened to them
        self.looked = 0.0                    # when a player last looked for something to click
        self.scripts, self.shown, self.sent, self.quiet, self.up = scripts, {}, 0, False, {}
        layouts = [ident for ident, row in self.controls.items() if row['layout']]
        job = world.config('class', getattr(player, 'job', 0)) or {}
        self.layout = job.get('layout') or (layouts[0] if layouts else 0)

    # ---- the controls of the editor ----

    def set_state(self, ident, state):
        if ident not in self.controls:
            raise Fault(f'没有索引为 {ident} 的界面控件')
        self.state[ident] = state

    def visible(self, ident):
        at, seen = ident, set()
        while at in self.controls and at not in seen:
            seen.add(at)
            row = self.controls[at]
            if row['layout']:
                return at == self.layout
            if self.state.get(at, HIDDEN if row['hidden'] else OPEN) != OPEN and not (at in self.added and at not in self.state):
                return False
            if not row['in'] or row['in'] not in self.controls:
                return at in self.added
            at = row['in']
        return False

    def buttons(self):
        """(number, name) of every button the player can press now."""
        return [(ident, self._words(ident)) for ident, check in self.targets().items() if 'hit_px' in check or 'by_key' in check]

    def _words(self, ident):
        row = self.controls[ident]
        return row['text'] or row['name']

    def _order(self, ident):
        """The first native child stands in front. Use the same order within a group."""
        path = [ident]
        while (parent := self.controls[path[0]]['in']) in self.controls and not self.controls[parent]['layout']:
            path.insert(0, parent)
        return tuple(self.controls[i].get('order', 0) for i in path), path[0]

    def targets(self):
        """Reachable spots on visible native buttons. Never count an editor key code as an actual key press."""
        found, above, keys = {}, [], {}
        for ident in sorted((i for i in self.native if self.visible(i)), key=self._order):
            row = self.controls[ident]
            order, top = self._order(ident)
            check = found[ident] = {'control_id': ident, 'group_id': top, 'name': row['name'], 'kind': row['kind']}
            if row['kind'] == 'custom_button':
                for field in ('key', 'gamepad_key'):
                    value = row['row'].get(field)
                    if value:
                        check[field] = value
                        if (field, value) in keys:
                            self.key_conflicts.add((field, value, keys[field, value], row['name']))
                        keys[field, value] = row['name']
            box = _button_box(row)
            if box is None:
                check['blocked'] = '无法确认旋转后的点击区域'
            elif any(lo >= hi for lo, hi in box):
                check['blocked'] = '点击区域不在画面内'
                if row['kind'] == 'button' and row['row'].get('key_index') and any(_listens(site, top, ident) for _, site in self.player.listeners.get(PRESSED, ())):
                    check['by_key'] = row['row']['key_index']      # on a computer its key still presses it
                    check['blocked'] = '点击区域不在画面内，电脑上只能按快捷键触发，手机上点不到'
            elif self.cooldowns.get(ident, 0) > self.world.now + 1e-6:
                check['blocked'] = '还在冷却'
            elif not any(_listens(site, top, ident) for _, site in self.player.listeners.get(PRESSED, ())):
                check['blocked'] = '玩家节点图没有处理这个按钮的触发事件'
            else:
                spot = self._hit_spot(box, above, order)
                if spot:
                    check['hit_px'] = spot
                else:
                    check['blocked'] = '点击采样点被其他控件遮挡'
            if box:
                above.append(box)
            if ident not in self.button_checks or 'hit_px' in check:
                self.button_checks[ident] = check
        return found

    def _hit_spot(self, box, above, order):
        # Prefer the centre, then try exposed portions of a partially covered button.
        for u in (.5, .1, .9):
            for v in (.5, .1, .9):
                point = [a + t * (b - a) for t, (a, b) in zip((u, v), box)]
                if any(all(a <= p <= b for p, (a, b) in zip(point, other)) for other in above):
                    continue
                if self.host:
                    layer = self._ask('hit', x=point[0], y=point[1], blocker=True).get('layer')
                    if layer in self.controls and self._order(layer)[0] < order:
                        continue
                return point

    def press(self, ident):
        """Check the current layout and the actual hit area before raising the editor event."""
        target = self.targets().get(ident)
        if not target:
            raise ValueError('按钮不在当前画面上')
        if 'blocked' in target and 'by_key' not in target:
            raise ValueError(f"按钮「{target['name']}」{target['blocked']}")
        self.cooldowns[ident] = self.world.now + self.controls[ident]['row'].get('cooldown_seconds', 0)
        self.world.emit(self.player, PRESSED, self.player, self.player.guid, target['group_id'], ident)
        return target

    # ---- cards ----

    def ask(self, index, seconds, results, shown, least, most, usual=()):
        choice = Choice(index, results, shown, least, most, list(usual))
        self.cards = [c for c in self.cards if c.index != index] + [choice]
        if seconds > 0:
            choice.tick = self.world.later(seconds, lambda: self.answer(choice, choice.usual, TIMED_OUT))
        return choice

    def answer(self, choice, picked, why=BY_PLAYER):
        if choice not in self.cards:
            return
        self.cards.remove(choice)
        if choice.tick:
            choice.tick.cancel()
        self.world.emit(self.player, CHOSEN, self.player, picked, why, choice.index)

    # ---- the scripts ----

    def begin(self):
        """Put up the layers whose controls carry scripts."""
        if not self.scripts:
            return
        w = self.world
        bindings, self.sources = w.book.scripts()
        self.on = {}                          # layer -> the scripts on its controls
        for row in bindings['script_bindings']:
            layer, at = row['control_guid'], row['control_guid']
            while at in self.controls and not self.controls[at]['layout']:
                layer, at = at, self.controls[at]['in']
            if row['control_guid'] in self.controls and row['script_guid'] in self.sources:
                self.on.setdefault(layer, []).append((row['control_guid'], row['script_guid'], row.get('params', {})))
        if not self.on:
            return
        from lua_host import LuaHost

        bound = {}
        for row in bindings['script_bindings']:
            if row['script_guid'] in self.sources:
                path, source = self.sources[row['script_guid']]
                bound.setdefault(row['control_guid'], []).append({'path': path, 'source': source, 'params': row.get('params', {})})
        kept = [int(row['template_guid']) for row in bindings['templates']]
        kept += [ident for ident, row in self.controls.items() if row['in'] not in self.controls and not row['layout']]    # a script makes copies of any 控件组 in the library by its number
        templates = {ident: described(self.controls, ident, bound) for ident in dict.fromkeys(kept) if ident in self.controls}
        self.host = LuaHost(None, timeout=30)
        self._ask('open', width=1600, height=900, templates=templates, files=dict(self.sources.values()), variables=self._variables(), now=(OPENS + w.seed) * 1000,
                  device=self.device)
        self._layers()
        self.settle()

    def _layers(self):
        """Layers come up with the layout they are in and show when their state says so."""
        for layer, scripts in self.on.items():
            at = self.controls[layer]['in']
            if layer not in self.up:
                if at != self.layout and layer not in self.added:
                    continue
                self.up[layer] = None
                rows = [{'path': self.sources[script][0], 'source': self.sources[script][1], 'on': on, 'params': params} for on, script, params in scripts]
                self.up[layer] = self.visible(layer)
                self._ask('layer', guid=layer, spec={**described(self.controls, layer), 'active': self.up[layer]}, scripts=rows)
            elif self.up[layer] != self.visible(layer):
                self.up[layer] = self.visible(layer)
                self._ask('show', guid=layer, active=self.up[layer])

    def _ask(self, op, **given):
        if not self.host:
            return {}
        if op not in ('offers', 'words', 'screen', 'hit'):
            self.text = None
        try:
            found = self.host.request(op, soft=True, **given)
        except ValueError as exc:
            self.world.script_problem(str(exc))
            self.close()
            return {}
        for line in found.get('errors', ()):
            self.world.script_problem(line)
        return found

    def _variables(self):
        """The variables the scripts can read, those that changed since the last time."""
        found = []
        for scope, unit in (('Level', self.world.level), ('PlayerSelf', self.player), ('AvatarSelf', self.player.character)):
            for name, value in unit.vars.items():
                value = 0 if value is None and unit.tokens.get(name) == 'Ety' else plain(value)
                if value is not None and self.shown.get((scope, name), '\0') != value:
                    self.shown[scope, name] = value
                    token = unit.tokens.get(name)
                    found.append({'scope': scope, 'name': name, 'value': value, **({'type': token} if token in ('Cred', 'L<Cred>') else {})})
        return found

    def receive(self, name, given):
        self._ask('receive', name=name, params=[0 if one is None else plain(one) for one in given], types=[{'type': kind_of(one)} for one in given])

    def settle(self):
        """Bring the scripts up to the time of the level and pass on what they send."""
        if not self.host:
            return
        self._layers()
        rows = self._variables()
        if rows:
            self._ask('variables', rows=rows, notify=True)
        gone = self.world.now - self.time
        if gone < .25 and not self.world.machine.plans and self.text is not None:      # nobody answers but the script itself
            return
        self.time = self.world.now
        found = self._ask('tick', dt=gone, take=True)
        self.text = found.get('words', '')
        for packet in found.get('packets', ()):
            self.sent, self.quiet = self.sent + 1, False
            given = [[] if kind.endswith('List') and one == {} else one for one, kind in zip(packet['params'], packet['types'])]
            self.world.from_script(self.player, packet['name'], given)

    def offers(self):
        """What the scripts let the player press: rows with id, name, text and place."""
        found = {'controls': [], 'keys': [], 'deaf': [], **self._ask('offers')}
        self.deaf.update(found['deaf'])
        if self.device == 'KeyboardAndMouse':        # a finger reaches what a mouse without a pointer cannot
            self.heard.update(row['name'] for row in found['controls'])
        return found

    def words(self):
        """Everything the scripts write on the screen now."""
        if self.text is None:
            self.text = self._ask('words').get('words', '')
        return self.text

    def picture(self):
        """What the scripts draw now, as the drawing list of the plugin's runtime, or nothing without scripts."""
        return self._ask('screen') if self.host else None

    def hit(self, x, y):
        """The control a click at X, Y (1600 × 900, y up) reaches: id, name and text, or nothing."""
        return self._ask('hit', x=x, y=y) if self.host else {}

    def look(self):
        """Note text that does not fit its box now. Controls past the edges are left alone: backdrops reach past them on purpose."""
        picture = self.picture()
        if not picture:
            return
        from miliastra.client.draw import layout
        width, height = picture['width'], picture['height']
        for item in picture['paint']:
            box, name = item['box'], item.get('name') or str(item.get('id'))
            if item['left'] + item['width'] <= 0 or item['left'] >= width or item['bottom'] + item['height'] <= 0 or item['bottom'] >= height:
                continue                 # nobody sees it, so nobody sees it cut short
            if item.get('text') and item['kind'] in ('textbox', 'textwindow') and box['width'] > 0 and box['height'] > 0:
                try:
                    fits = layout(item)['fits']
                except OSError:          # no font on this computer to measure with
                    return
                if not fits:
                    self.unfit.add(name)

    def click(self, ident, share=None, point=None):
        return self._ask('press', id=ident, share=list(share) if share is not None else None, point=point)

    def key(self, name):
        self._ask('key', name=name)

    def close(self):
        if self.host:
            try:
                self.look()
            except (ValueError, KeyError, TypeError):
                pass
            self.host.close()
            self.host = None


def kind_of(value):
    """The kinds of numbers a script would otherwise take for whole ones."""
    if isinstance(value, Credential):
        return 'PlayerCredential'
    if isinstance(value, list):
        return kind_of(value[0]) + 'List' if value else ''
    return 'Float' if isinstance(value, float) else 'Vector3' if isinstance(value, tuple) else ''


def plain(value):
    """A value a script can take; nothing for entities and structures of them."""
    if isinstance(value, Credential):
        return str(value)
    if isinstance(value, tuple):
        return {'x': value[0], 'y': value[1], 'z': value[2]}
    if isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, list):
        found = [plain(one) for one in value]
        return found if all(one is not None for one in found) else None
    if isinstance(value, dict):
        found = {str(key): plain(one) for key, one in value.items()}
        return found if all(one is not None for one in found.values()) else None
    return getattr(value, 'guid', None) or None
