"""Curated paths through the guide. Tasks are recommendations, not additional platform rules."""
import re

from platform_version import DEFAULT_VERSION

# Keep short, nonliteral questions useful even when the guide has no page named after the mechanic.
TASKS = {
    'moving-platform': (
        r'电梯|升降(平台|机|台|梯)|移动平台|载人平台|移动踏板|\b(elevator|moving platform)\b',
        '移动平台',
        (
            ('mhnmcmipncrg', '平台运动', '选择路径或定点运动，核对运动器能否叠加。'),
            ('mhuqbn9yn5bu', '踏面碰撞', '先检查平台的原生碰撞和实际缩放。'),
            ('mhn9vpia00qc', '角色搭乘', '检查地块接缝和射线检测。站上、随行、停靠和离开须在编辑器试玩。'),
            ('mho2hirgodxi', '性能限制', '核算平台和附属组件的负载。'),
            ('mhuiob9dg1dm', '补充碰撞', '踏面缺口可考虑额外碰撞，避免扩大到可见轮廓之外。'),
            ('mhlb1vivioys', '负载优化', '多台同时运动时检查场景负载。'),
            ('mh333vim2h44', '停靠路线', '检查路径点与停靠位置。'),
        ),
    ),
    'multiplayer': (
        r'多人(出生|复苏|分队|对战)|分队出生|分阵营|分组出生|出生点.{0,8}复苏|(?:16|十六)\s*人',
        '多人分队与复苏',
        (
            ('mhn9vpia00qc', '人数与点位', '先核对目标版本和模式的容量。'),
            ('mhe1ixri46ta', '阵营', '核对每组参赛席位的阵营。'),
            ('mhfvn30ctm9c', '出生位置', '将预设点对应到出生和复苏配置。'),
            ('mh796lr44x0e', '复苏', '检查所有角色倒下后的复苏流程。'),
            ('mhctmgi51lpo', '玩家模板', '核对每个玩家使用的模板。'),
        ),
    ),
    'timed-trigger': (
        r'限时(挑战|到达|过关)|倒计时|计时触发|超时(失败|结算)',
        '限时触发',
        (
            ('mhufb90zbnts', '计时', '核对间隔、序列和重复触发条件。'),
            ('mh8w69rzuc3i', '进入区域', '用触发器判断是否到达。'),
            ('mhn95di01j84', '触发对象', '确认触发源和检测条件匹配。'),
            ('mhx1du08nhwo', '胜负', '分别验证先到达和先超时的结果。'),
        ),
    ),
    'client-button': (
        r'按钮.{0,8}(点击|点不|无响应|没反应|开关|切换)|点击按钮|按钮交互',
        '客户端按钮',
        (
            ('mhtakr07vej4', '点击回调', '核对回调、激活和可见性。'),
            ('mhbgxf0nynww', '脚本挂载', '检查脚本实际绑定到的控件。'),
            ('mhso200yz3h4', '命中区域', '检查光标碰撞盒和遮挡。'),
        ),
    ),
    'notification': (
        r'玩家通知|向玩家发送通知',
        '玩家通知',
        (
            ('mhb4giryqciu', '通知配置', '核实数据管理中的基础结构体。'),
            ('mh3fmi0t99ns', '数据类型', '检查通知字段和列表元素类型。'),
            ('mhw66orrrfkm', '发送', '核对请求向玩家发送通知所需的端口和绑定。'),
            ('mhn7ko01v3yw', '接收', '检查玩家通知获取时的结构体列表。'),
        ),
    ),
    'mirror-save': (
        r'镜像存档|跨玩家存档',
        '镜像存档',
        (
            ('mhsqkq95pkk2', '存档配置', '核实镜像模板及对应结构体。'),
            ('mh3fmi0t99ns', '数据类型', '核对启用模板的结构体。'),
            ('mhw66orrrfkm', '请求', '配置请求事件名。'),
            ('mhn7ko01v3yw', '回调', '检查返回的玩家凭证和结构体字典。'),
        ),
    ),
}
EXAMPLES = ('moving-platform', 'multiplayer', 'timed-trigger', 'client-button')


def related(query, records, matches, limit, version):
    """Keep direct ID/URL lookups and older evidence untouched; never exceed the document limit."""
    if version != DEFAULT_VERSION:
        return [], matches
    selected = [(key, title, links) for key, (pattern, title, links) in TASKS.items() if re.search(pattern, query)]
    if not selected:
        return [], matches
    by_id = {record['id']: (record, lines) for record, _, lines in records}
    ranked = {}
    # Interleave multiple tasks so a small limit still surfaces more than one topic.
    for i in range(max(len(links) for _, _, links in selected)):
        for _, _, links in selected:
            if i < len(links):
                ident = links[i][0]
                if ident in by_id and ident not in ranked:
                    row, lines = by_id[ident]
                    ranked[ident] = {**row, 'excerpts': [s[:500] for s, _ in lines if s.strip() and not s.startswith('#')][:3]}
    # Retain exact article matches, excerpts and the normal lexical fallback.
    direct = {r['id']: r for r in matches if r['title'].casefold() == query}
    ranked = {**direct, **ranked, **{r['id']: r for r in matches}}
    visible = set(list(ranked)[:limit])
    tasks = []
    for key, title, links in selected:
        steps = [{'document': ident, 'topic': topic, 'suggestion': tip}
                 for ident, topic, tip in links if ident in visible]
        if not steps:
            continue
        task = {'id': key, 'title': title, 'steps': steps}
        if key in EXAMPLES:
            task['example'] = f'samples/worked-examples/{key}/game.json'
        tasks.append(task)
    return tasks, list(ranked.values())
