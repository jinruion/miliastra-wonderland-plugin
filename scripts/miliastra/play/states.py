"""Motion effects from mhou93r2pxv2. The fixture associates a level's status with
an effect explicitly. Neither an effect-pool index nor a name is a status ID.
"""
import math

from authoring_io import require_fields
from miliastra.play.values import NOWHERE, add, facing, flat, joined, sub, turned


def check_status(row):
    if not isinstance(row, dict) or row.get('kind') not in ('lock', 'sit', 'move'):
        raise ValueError('状态效果选 lock、sit 或 move')
    if row['kind'] == 'lock':
        require_fields(row, ('kind',))
    elif row['kind'] == 'sit':
        require_fields(row, ('kind', 'target_guid', 'socket_m', 'socket_deg', 'offset_m', 'rotation_deg'))
        if 'target_guid' in row and (type(row['target_guid']) is not int or row['target_guid'] <= 0):
            raise ValueError('坐点目标 GUID 应为正整数')
    else:
        require_fields(row, ('kind', 'position_m', 'speed_mps', 'radius_m'), ('position_m', 'speed_mps', 'radius_m'))
        if any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in (row['speed_mps'], row['radius_m'])) or not row['speed_mps']:
            raise ValueError('移动速度应为正数，目标半径不能为负')
    for name in ('socket_m', 'socket_deg', 'offset_m', 'rotation_deg', 'position_m'):
        if name in row:
            vector = row[name]
            if not isinstance(vector, list) or len(vector) != 3 or not all(type(v) in (int, float) and math.isfinite(v) for v in vector):
                raise ValueError(f'{name} 需要三维向量')


class States:
    def __init__(self, world, fixture):
        self.world, self.effects, self.active, self.ground = world, fixture, {}, None

    def bind(self, unit, status):
        row = self.effects.get(str(status.id))
        if not row or row['kind'] == 'lock' or unit.kind != 'character':
            return
        if unit in self.active:
            self.interrupt(unit)
        target = self.world.units.get(row['target_guid']) if 'target_guid' in row else status.source
        if row['kind'] == 'sit' and (target is None or target.here() is unit or not target.alive):
            self.world.problem('seat_target', None, '坐点未指定有效的挂接实体')
            return
        self.world.space.stand(unit)
        self.active[unit] = status, row, target
        if row['kind'] == 'sit':
            self.seat(unit, target, row)

    def unbind(self, unit, status):
        if unit in self.active and self.active[unit][0] is status:
            del self.active[unit]

    def interrupt(self, unit, *, seated_only=False):
        from miliastra.play.combat import DISPELLED

        if unit in self.active:
            status, row, _ = self.active[unit]
            if not seated_only or row['kind'] == 'sit':
                self.world.combat.drop(unit, status, DISPELLED, None)

    def locked(self, unit):
        return unit.kind == 'creature' and bool(self.effects) and any(self.effects.get(str(s.id), {}).get('kind') == 'lock' for s in unit.statuses)

    def step(self, dt):
        for unit, (status, row, target) in list(self.active.items()):
            if unit.down or not unit.alive:
                self.interrupt(unit)
            elif row['kind'] == 'sit':
                if target.alive:
                    self.seat(unit, target, row)
                else:
                    self.interrupt(unit)
            else:
                self.walk(unit, row, dt)

    def seat(self, unit, target, row):
        rotation = joined(target.rot, row.get('socket_deg', NOWHERE))
        anchor = add(target.pos, turned(target.rot, row.get('socket_m', NOWHERE)))
        position = add(anchor, turned(rotation, row.get('offset_m', NOWHERE)))
        self.world.space.move(unit, position, joined(rotation, row.get('rotation_deg', NOWHERE)))

    def pace(self, unit):
        """Report the effective horizontal movement of a bound character."""
        _, row, _ = self.active[unit]
        if unit.down or not unit.alive or row['kind'] != 'move':
            return [0., NOWHERE]
        dx, _, dz = sub(row['position_m'], unit.pos)
        away = math.hypot(dx, dz)
        if away <= row['radius_m']:
            return [0., NOWHERE]
        speed = self.world.combat.speed(unit, row['speed_mps'])
        return [speed, (dx/away*speed, 0., dz/away*speed)]

    def walk(self, unit, row, dt):
        """Drive horizontal inputs, not a teleport. Stop at unsupported or unknown ground."""
        from miliastra.play.ground import Ground, STRIDE

        goal, radius = row['position_m'], row['radius_m']
        away = flat(goal, unit.pos)
        if away <= radius:
            self.active.pop(unit)
            return
        step = min(away, self.world.combat.speed(unit, row['speed_mps']) * dt)
        if step <= 0:
            return
        if self.ground is None:
            self.ground = Ground(self.world)
        x, y, z = unit.pos
        dx, _, dz = sub(goal, unit.pos)
        stand, reason, _ = self.ground.stand(x, z, y, start=True)
        # Bound work even if a fixture asks for an extreme speed.
        count = min(128, math.ceil(step / STRIDE))
        for k in range(1, count + 1):
            if stand is None:
                break
            share = min(step, STRIDE * k) / away
            ax, az = x + share * dx, z + share * dz
            stand, reason, _ = self.ground.advance((unit.pos[0], stand, unit.pos[2]), ax, az)
            if stand is None:
                break
            self.world.space.move(unit, (ax, stand + .02, az), facing((dx, 0, dz)))
            if flat(goal, unit.pos) <= radius + 1e-8:
                self.active.pop(unit)
                break
        if stand is None:
            self.world.problem('status_movement', None, f'移动到指定点受阻，地面检查结果为 {reason}')
            self.active.pop(unit)
