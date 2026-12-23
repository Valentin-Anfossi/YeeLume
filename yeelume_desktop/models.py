"""Qt list model exposed to QML."""

from PySide6.QtCore import QAbstractListModel, QModelIndex, Qt

from .colors import display_hex
from .utils import int_or

ROLES = ["name", "host", "online", "power", "bright", "hex", "ct", "hue", "sat", "colorMode", "model", "id"]
ROLE_KEYS = {Qt.UserRole + 1 + i: r.encode() for i, r in enumerate(ROLES)}


class BulbModel(QAbstractListModel):
    """Lignes = dicts {"host", "name", "bulb": Bulb|None, "snap": dict}."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = []

    def roleNames(self):
        return ROLE_KEYS

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._rows)

    def data(self, index, role):
        if not index.isValid():
            return None
        key = ROLE_KEYS.get(role)
        if key is None:
            return None
        rec = self._rows[index.row()]
        b = rec["bulb"]
        p = b.props if b is not None else {}
        k = key.decode()
        if k == "name":
            return rec["name"]
        if k == "host":
            return rec["host"]
        if k == "id":
            return rec.get("id") or rec["host"]
        if k == "online":
            return b is not None
        if k == "power":
            return p.get("power") == "on"
        if k == "bright":
            return int_or(p.get("bright"), 100)
        if k == "hex":
            return display_hex(p)
        if k == "ct":
            return int_or(p.get("ct"), 4000)
        if k == "hue":
            return int_or(p.get("hue"), 0)
        if k == "sat":
            return int_or(p.get("sat"), 100)
        if k == "colorMode":
            return int_or(p.get("color_mode"), 0)
        if k == "model":
            return p.get("model", "")
        return None

    def set_rows(self, rows):
        self.beginResetModel()
        self._rows = rows
        self.endResetModel()

    def row_changed(self, row):
        self.dataChanged.emit(self.index(row), self.index(row), list(ROLE_KEYS.keys()))

    def find_row(self, host):
        for i, rec in enumerate(self._rows):
            if rec["host"] == host:
                return i
        return -1

    def row(self, i):
        return self._rows[i] if 0 <= i < len(self._rows) else None
