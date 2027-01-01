"""Timestamp bookkeeping for semantic DOP edits, separate from the parser."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
from functools import wraps


def _item(document, index):
    items = document['Sidecar']['Source']['Items'].sequence()
    if type(index) is not int or not 0 <= index < len(items):
        raise IndexError('item_index must select an existing DOP item')
    return items[index]


def mark_modified(document, item_index=0):
    """Refresh the edited item's modification time and the sidecar timestamp."""
    item = _item(document, item_index)
    now = datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z')
    item['ModificationDate'] = now
    document['Sidecar']['Date'] = now


@contextmanager
def track_item_changes(document, item_index=0):
    item = _item(document, item_index)
    # Check duplicate timestamp keys before modifying application data.
    for table, key in ((item, 'ModificationDate'), (document['Sidecar'], 'Date')):
        try:
            table[key]
        except KeyError:
            pass
    before = deepcopy(item)
    yield
    if item != before:
        mark_modified(document, item_index)


def modifies_dop(method):
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        with track_item_changes(self.document, kwargs.get('item_index', 0)):
            return method(self, *args, **kwargs)
    return wrapped
