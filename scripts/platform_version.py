"""Single default for the reference target, independent of the plugin and file format versions."""

DEFAULT_VERSION = '7.3'

# Server palette delta recorded by prepare_node_table. This is a lower bound,
# not proof that every other entry in the current table existed in older games.
SERVER_ADDED_73 = frozenset({863, 864, *range(4547, 4552), *range(4553, 4562)})


def node_version_error(ident, version):
    """Reject known incompatibilities only. A missing editor stamp proves nothing."""
    if version in ('7.1', '7.2') and ident in SERVER_ADDED_73:
        return f'节点 {ident} 从 7.3 起可用，不能写入 {version} 关卡。'
    return None
