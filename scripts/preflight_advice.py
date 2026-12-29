"""Read-only next steps tied to existing findings. No inferred identifiers or generated edits."""
import re


def graph_advice(diagnostics, reviews):
    """Show the compiler's actual port names only when the referenced node can be identified."""
    from graph_language import ports
    from node_table import nodes

    found = {nodes()[row['type_id']]['zh']: row for row in reviews}
    for issue in diagnostics:
        if issue.get('port_evidence', {}).get('documented_outputs') == []:
            issue['advice'] = '将调用单独写成一行。后续需要值时，接到实际提供该类型值输出的查询节点。'
            continue
        text = issue.get('message', '')
        hit = re.search(r'「([^」]+)」(没有输入|没有输出|没有这么多输入|的类型对不上|的类型没法确定|的「)', text)
        if not hit or hit[1] not in found:
            continue
        item = found[hit[1]]
        row = nodes()[item['type_id']]
        side = 'out' if hit[2] == '没有输出' else 'in'
        label = '输出' if side == 'out' else '输入'
        choices = [f'{name}（{kind}）' for name, kind in ports(row, side)[0] if kind != '流程']
        if not choices or item['status'] != 'matched':
            issue['advice'] = f'用 nodes_lookup 查询「{item["call"]}」并核对图类型。泛型和动态端口还要对照工程声明。'
            continue
        issue['advice'] = f'核对「{item["call"]}」的值{label}及其类型。可用{label}有' + '、'.join(choices) + '。'
        issue['node_type_id'] = row['id']


def _native_action(issue):
    error = issue.get('error')
    if issue.get('code') == 'native_port_type_mismatch':
        return f'端口的类型编号为 {issue["actual"]}，声明要求 {issue["expected"]}。核对节点定义及引脚类型，再重新连线。'
    if error == 'connected type mismatch':
        a, b = issue['types']
        return f'当前节点与节点 {issue["source"]} 的类型编号为 {a}、{b}，请用类型相同的值输出和输入重新连接。'
    if error == 'multiple data input providers':
        return '这个值输入有多个来源。保留一个来源，或先用选择节点合并结果再接入。'
    if error == 'dangling edge':
        return f'节点 {issue["source"]} 不在当前图内。确认它是否被删除或移到其他图，再从当前图中选择端点。'
    if error == 'invalid edge direction':
        return '将流程输出接流程输入，值输出接值输入。检查当前连线两端是否同为输入、同为输出或混用了流程和值。'
    if error in ('instance port absent from contract', 'data edge port absent', 'execution edge port absent'):
        return '按节点定义核对端口方向和索引。若节点换过类型或声明，按新签名重接该端口。'
    if error in ('port contract unresolved', 'data edge contract unresolved', 'execution edge contract unresolved'):
        return '先补齐该节点的声明或同版本编辑器样本。现有资料不足以确定端口，保留原连线待核对。'
    if error == 'struct identity mismatch':
        return '核对连线两端引用的结构体声明。即使成员同名，结构体标识也必须一致。'


def native_advice(report):
    for group in ('issues', 'unresolved'):
        for index, issue in enumerate(report[group]):
            action = _native_action(issue)
            if action:
                yield {'group': group, 'index': index, 'action': action,
                       **{k: issue[k] for k in ('graph', 'node', 'port', 'target', 'providers', 'ports') if k in issue}}


def limit_advice(warning):
    advice = {
        'graph-node-count-exceeded': ('effective_nodes', '按调用展开估算，单图节点', '核对重复的复合节点调用，按独立逻辑拆图后重新估算。'),
        'composite-node-count-exceeded': ('own_nodes', '复合节点内部直接节点', '分拆复合节点，并复查调用图展开后的数量。'),
        'signal-count-exceeded': ('used', '信号', '核对发送和监听点，合并重复声明前先确认各端参数类型及顺序。'),
        'composite-count-exceeded': ('used', '复合节点', '核对调用点，复用等价的复合节点定义。'),
    }.get(warning['type'])
    if advice:
        key, name, action = advice
        warning['advice'] = f'{name}超出上限 {warning[key] - warning["max"]} 个。{action}'


def platform_advice(checks):
    for row in checks:
        if row['status'] == 'passed' or not isinstance(row.get('detail'), dict):
            continue
        detail = row['detail']
        if row['rule'] == 'movers.compatibility':
            a, b = detail['types']
            i, j = detail['indices']
            prefix = f'核对 active[{i}]（{a}）与 active[{j}]（{b}）。'
            if row['status'] == 'not_checked':
                row['advice'] = prefix + '该版本的文字说明与表格不一致，先在同版本编辑器验证能否同时启用。'
            else:
                row['advice'] = prefix + '请错开启用时间，或仅保留一个运动器处于激活状态，再检查其余组合。'
        elif row['status'] == 'failed' and 'maximum' in detail and 'actual' in detail:
            maximum, actual = detail['maximum'], detail['actual']
            if isinstance(actual, list):
                items = [f'filters_per_template[{i}] 超出 {count - maximum} 项'
                         for i, count in enumerate(actual) if count > maximum]
                row['advice'] = '、'.join(items) + f'。每个模板最多 {maximum} 项，请拆分后再检查模板总数。'
            else:
                field = {
                    'creature.skill_limit': 'skill_count', 'timer.sequence_limit': 'sequence 时间点数',
                    'timer.entity_limit': '该实体的定时器数量', 'photo_button.classic_limit': '经典模式拍照按钮数量',
                    'combat_filter.template_limit': 'filters_per_template 的模板数',
                    'mirror_archive.single_template': 'enabled_templates',
                }.get(row['rule'], row['rule'].split('.')[-1])
                row['advice'] = f'将 {field} 控制在 {maximum} 以内，当前 {actual}，至少减少 {actual - maximum}。'


def resource_advice(report, mode):
    records = {(row['type'], row['id']): row for row in report['resources']}
    for group in ('errors', 'unresolved'):
        for index, issue in enumerate(report[group]):
            kind, ident = issue['type'], issue['id']
            key = f'{kind} {ident}'
            row = records.get((kind, ident), {})
            actions = {
                'resource absent': f'核验目录中没有 {key}。核对资源类型和原始编号，再提供目标版本和模式下的目录证据。',
                'mode mismatch': f'{key} 登记的模式是 {row.get("mode")}，工程要求 {mode}。请核对模式，选择已确认适用的资源。',
                'resource metadata only declared': f'{key} 只有项目声明。请核对目录来源和目标版本，模型还需匹配原生样本。',
                'resource dimensions unknown': f'为 {key} 提供实测尺寸和来源。',
                'model dimensions lack a sample-bound measurement record': f'为 {key} 补充同一原生样本的尺寸记录，核对样本摘要、模式、版本和测量方法。',
                'resource dimensions mismatch': f'{key} 的目录尺寸是 {row.get("dimensions")}。复核单位与用途声明的尺寸。',
                'dependency completeness unknown': f'核对 {key} 的依赖清单，确认无依赖后方可声明空列表。',
            }
            if issue['error'] in actions:
                yield {'group': group, 'index': index, 'type': kind, 'id': ident,
                       'action': actions[issue['error']], 'version': report['version'], 'mode': mode}
