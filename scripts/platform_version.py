"""Single default for the reference target, independent of the plugin and file format versions."""

DEFAULT_VERSION = '7.3'

# Server palette delta recorded by prepare_node_table. This is a lower bound,
# not proof that every other entry in the current table existed in older games.
SERVER_ADDED_73 = frozenset({863, 864, *range(4547, 4552), *range(4553, 4562)})
