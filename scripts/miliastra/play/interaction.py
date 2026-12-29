"""Offline replies for the server nodes in guides mhw66orrrfkm and mhn7ko01v3yw.

Each play has its own simulated accounts, mailboxes, request windows and snapshots.
No fixture reads an account, persists a save or contacts the platform.
"""
from collections import defaultdict, deque
from copy import deepcopy
from dataclasses import dataclass

from authoring_io import require_fields, schema
from level_inventory import fields, vals
from miliastra.native.core import get
from miliastra.play.values import members

NICKNAMES, FRIENDS, SENT, RECEIVED, MIRRORS = 4549, 4550, 4555, 4556, 4560
OK, TIMEOUT, LIMITED, FAILED, FULL = range(6900, 6905)
WINDOWS = {NICKNAMES: (5, 50), FRIENDS: (5, 1), SENT: (10, 10), RECEIVED: (10, 10), MIRRORS: (5, 20)}


@dataclass(frozen=True)
class Credential:
    number: int

    def __str__(self):
        return f'sim:{self.number}'


def checked(data):
    """Reject ambiguous player/record numbers and unknown fields, including in CLI fixtures."""
    from miliastra.play.states import check_status

    schema(data, ('schema', 'players', 'notifications', 'faults', 'notification_sizes', 'statuses'), ('schema',), version=1)
    for key in ('players', 'notifications', 'statuses', 'faults', 'notification_sizes'):
        rows = data.get(key, {})
        if not isinstance(rows, dict):
            raise ValueError(f'simulation.{key} 应为对象')
        for number, row in rows.items():
            if key in ('faults', 'notification_sizes'):
                if key == 'faults' and row not in ('failure', 'timeout'):
                    raise ValueError('请求故障应为 failure 或 timeout')
                if key == 'notification_sizes' and (type(row) is not int or row < 0):
                    raise ValueError('通知数据量应为非负整数')
                continue
            if not isinstance(number, str) or not number.isascii() or not number.isdecimal() or number.startswith('0'):
                raise ValueError(f'simulation.{key} 使用正整数编号')
            if key == 'statuses':
                check_status(row)
            elif key == 'notifications':
                require_fields(row, ('structure', 'capacity'), ('structure', 'capacity'))
                if not all(type(v) is int and v > 0 for v in row.values()):
                    raise ValueError('通知结构体编号与容量应为正整数')
            else:
                require_fields(row, ('nickname', 'friends', 'saved', 'allow_upload', 'mirror'))
                friends = row.get('friends', [])
                if not isinstance(friends, list) or not all(type(k) is int and k > 0 and k != int(number) for k in friends) or len(set(friends)) != len(friends):
                    raise ValueError('好友使用其他玩家的编号，不可重复')
                if not isinstance(row.get('nickname', ''), str) or not isinstance(row.get('mirror', {}), dict):
                    raise ValueError('昵称应为字符串，镜像应为结构体')
                if any(type(row.get(field, False)) is not bool for field in ('saved', 'allow_upload')):
                    raise ValueError('存档及允许上传标记应为布尔值')
    return data


class Interaction:
    def __init__(self, world, data):
        self.world, self.data = world, data
        self.people = {Credential(int(k)): v for k, v in data.get('players', {}).items()}
        self.events, self.left = [], set()
        self.replies = {}
        self.windows, self.mail, self.snapshots = defaultdict(deque), defaultdict(list), {}
        self.archive, self.primary, self.limits, self.lists = None, None, {}, set()
        enabled = [t for t in world.book.contents['mirror_templates'] if get(t, 1, 0) == 1]
        if len(enabled) == 1:
            template, = enabled
            binding = get(template, 2, default=b'')
            sid = get(binding, 2, 0)
            if get(binding, 1, 0) == 1 and sid:
                try:
                    layout = members(world.words, sid)
                except ValueError:
                    layout = []
                if layout and layout[0][1] == 'Int':
                    self.archive = f'Struct#{sid}'
                    self.primary = layout[0][0]
                    self.lists = {name for name, token in layout[1:] if token == 'L<Struct>'}
                # Editor save_mirror.gil: named list declarations on the enabled template.
                for row in vals(fields(template), 502):
                    name, limit = get(row, 4, default=b'').decode('utf-8', 'replace'), get(row, 3, 0)
                    if name and limit is not None:
                        self.limits[name] = limit
        for key, profile in self.people.items():
            if 'mirror' in profile:
                self.snapshots[key] = self.snapshot(profile['mirror'])

    def snapshot(self, row):
        if not self.primary or not isinstance(row, dict) or type(row.get(self.primary)) is not int:
            raise ValueError('镜像需要关卡启用的模板和该结构体的整数主键')
        if set(row) - self.lists - {self.primary}:
            raise ValueError('镜像字段与启用的镜像存档结构体不符')
        result = {self.primary: row[self.primary]}
        for name in self.lists:
            items = row.get(name, [])
            if not isinstance(items, list) or not all(isinstance(item, dict) for item in items):
                raise ValueError(f'镜像存档的「{name}」需要结构体列表')
            result[name] = deepcopy(items[:self.limits.get(name)])
        return result

    def allowed(self, player):
        return self.people.get(Credential(player.number), {}).get('allow_upload', False)

    def depart(self, player):
        """Publish a snapshot within this play only, and only on explicit departure."""
        if player in self.left:
            raise ValueError('玩家已经离场')
        if self.archive and self.allowed(player) and '2_mirror_1' in player.vars:
            self.snapshots[Credential(player.number)] = self.snapshot(player.vars['2_mirror_1'])
        self.left.add(player)
        self.world.screens[player].close()
        self.world.detach(player.character)
        self.world.detach(player)
        if len(self.left) == len(self.world.players) and self.world.book.version == '7.3':
            self.world.end('最后一名玩家离开')

    def _log(self, owner, event, name, code, delivered):
        if delivered:
            # Identical request names on two players must not satisfy each other's assertions.
            self.replies[owner.number, name] = code
        if len(self.events) < 128:
            self.events.append({'at': round(self.world.now, 3), 'owner': owner.id, 'event': event, 'request': name,
                                'result': code, 'delivered': delivered})

    def request(self, owner, event, name, cost, output, *, code=OK, on_success=None):
        """Deliver after the current flow. Timeouts emit only one response at ten seconds."""
        fault = self.data.get('faults', {}).get(name)
        seconds, maximum = WINDOWS[event]
        window = self.windows[event]
        now = self.world.now
        while window and now - window[0][0] >= seconds:
            window.popleft()
        if fault:
            code = TIMEOUT if fault == 'timeout' else FAILED
        elif code == OK and cost + sum(count for _, count in window) > maximum:
            code = LIMITED
        if code == OK and on_success:
            code = on_success()
        if code == OK and cost:
            window.append((now, cost))

        def reply():
            if not owner.alive or owner in self.left or owner.player in self.left:
                self._log(owner, event, name, code, False)
                return
            listeners = owner.listeners.get(event, ())
            pending = len(self.world.queue)
            payload = output(code, listeners)
            if payload is not None:
                self.world.emit(owner, event, name, code, *payload)
            self._log(owner, event, name, code, len(self.world.queue) > pending)

        self.world.later(10 if code == TIMEOUT else 0, reply)

    def nicknames(self, owner, keys, name):
        lookup = {Credential(p.number): p.name for p in self.world.players}
        values = {k: self.people.get(k, {}).get('nickname', lookup.get(k, '')) for k in keys if isinstance(k, Credential)}
        self.request(owner, NICKNAMES, name, len(keys), lambda code, _: (values if code == OK else {},),
                     code=OK if all(isinstance(k, Credential) for k in keys) else FAILED)

    def friends(self, owner, player, name):
        # Editor trial has no friend data. Only a supplied social fixture opts into this case.
        profile = self.people.get(Credential(player.number), {})
        keys = [Credential(n) for n in profile.get('friends', ())]
        saved = [k for k in keys if self.people.get(k, {}).get('saved') or k in self.snapshots]
        self.request(owner, FRIENDS, name, 1, lambda code, _: (saved if code == OK else [],))

    def send(self, owner, target, sender, content, name, config, token):
        template = self.data.get('notifications', {}).get(str(config))

        def enqueue():
            if not template or token != f"Struct#{template['structure']}" or not isinstance(content, dict):
                return FAILED
            if not isinstance(target, Credential) or self.data.get('notification_sizes', {}).get(name, 0) > 1000:
                return FAILED
            queue = self.mail[target, config]
            if len(queue) >= template['capacity']:
                return FULL
            queue.append((Credential(sender.number), deepcopy(content)))
            return OK

        self.request(owner, SENT, name, 1, lambda *_: (), on_success=enqueue)

    def receive(self, owner, player, config, name):
        template = self.data.get('notifications', {}).get(str(config))

        def deliver(code, listeners):
            # mhb4giryqciu: consume once, on the first matching callback, never on request.
            token = f"L<Struct#{template['structure']}>" if template else None
            for inst, site in listeners:
                if token and site.outs[4] != token:
                    continue
                recipient = player if player.alive and player not in self.left else None
                rows = self.mail.pop((Credential(player.number), config), []) if recipient and code == OK else []
                outs = (name, code, config, recipient, [row for _, row in rows], [key for key, _ in rows])
                self.world.queue.append((inst, site, outs, (RECEIVED, outs)))
                break

        self.request(owner, RECEIVED, name, 1, deliver, code=OK if template and player not in self.left else FAILED)

    def mirrors(self, owner, name, count, *, bounds=None, keys=None):
        valid = self.primary and count > 0 and (not bounds or bounds[0] <= bounds[1])
        if keys is not None:
            keys = list(keys)  # a graph may overwrite its list before the event fires
            if not all(isinstance(k, Credential) for k in keys):
                valid = False

        def select(code, _):
            if code != OK:
                return ({},)
            if keys is not None:
                rows = [(k, self.snapshots[k]) for k in keys if k in self.snapshots]
            elif bounds is not None:
                low, high = bounds
                rows = [(k, row) for k, row in self.snapshots.items() if low <= row[self.primary] <= high]
                rows.sort(key=lambda pair: pair[1][self.primary])
                if rows:
                    start = self.world.rng.randrange(len(rows))
                    rows = rows[start:] + rows[:start]
            else:
                rows = self.world.rng.sample(list(self.snapshots.items()), min(count, len(self.snapshots)))
            return (deepcopy(dict(rows[:count])),)

        self.request(owner, MIRRORS, name, count, select, code=OK if valid else FAILED)
