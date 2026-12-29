"""Compare a local Windows GIL with the pinned 7.3 layout without uploading it."""
import re

from check_editor_samples import scene_fields
from level_authoring import check_editor_version, check_root_registry, initial_level
from level_inventory import calibrated_container, fields, unique, vals
from miliastra.native.core import model_from_container
from platform_schema import EDITOR_BUILDS


def compare_editor(data):
    """Expose build numbers and structural differences only, never project records."""
    from miliastra.native.dynamic_nodes import witnesses

    header, root = calibrated_container(data)
    check_editor_version(data)
    build = fields(unique(root, 29, default=b''))
    label = unique(build, 1, default=b'').decode('ascii')
    match = re.fullmatch(r'(CN|OS)RELWin7\.3\.\d+', label)
    if not match:
        raise ValueError('需要 Windows 7.3 编辑器保存的 GIL')
    ids = [unique(build, i) for i in range(2, 6)]
    if not all(isinstance(value, bytes) and re.fullmatch(rb'[0-9]{1,16}', value) for value in ids):
        raise ValueError('缺少可核对的编辑器构建号')
    _, reference = calibrated_container(initial_level('reference', platform_version='7.3'))
    expected = scene_fields(reference)
    result = {
        'schema': 1, 'scope': 'local_structure_only', 'region': match[1], 'editor': label,
        'build': [x.decode('ascii') for x in ids], 'reference': EDITOR_BUILDS['7.3'][0][0].decode(),
        'same_build': unique(root, 29) == expected['editor'] and unique(root, 43) == expected['version'],
        'seats': len(vals(fields(unique(root, 14)), 1)),
    }
    try:
        if unique(root, 9) is None:
            raise ValueError('缺少界面根控件清单')
        check_root_registry(unique(root, 9))
        result['registry_matches'] = True
    except ValueError:
        result['registry_matches'] = False
    try:
        actual = scene_fields(root)
    except (ValueError, IndexError, KeyError, TypeError):
        # A customised level may have no default camera, player template or spawn.
        result['scene'] = {'status': 'uncomparable'}
    else:
        result['scene'] = {'status': 'compared', 'differences': [
            k for k in expected if k not in ('editor', 'version') and expected[k] != actual[k]
        ]}
    bindings = witnesses(model_from_container(header, root))
    owners = {node: {struct for n, struct in bindings if n == node} for node in (4553, 4556)}
    result['notification_bindings'] = {
        'send': len(owners[4553]), 'receive': len(owners[4556]),
        'paired': len(owners[4553] & owners[4556]),
    }
    return result
