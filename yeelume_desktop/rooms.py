"""Room persistence and room-wide light commands."""

from yeelume import load_config, new_id, save_config


class RoomController:
    """Manage rooms while the Backend exposes the QML-facing API."""

    def __init__(self, *, model, notify_q, translate, lights):
        self.model = model
        self._notify_q = notify_q
        self._tr = translate
        self._lights = lights

    def rooms(self):
        return [
            {
                "id": room.get("id") or f"room:{room.get('name', '')}",
                "name": room.get("name", ""),
                "emoji": room.get("emoji", "🚪"),
                "count": len(room.get("bulbs", [])),
                "bulbs": list(room.get("bulbs", [])),
            }
            for room in load_config().get("rooms", [])
        ]

    def _save_rooms(self, rooms):
        cfg = load_config()
        cfg["rooms"] = rooms
        save_config(cfg)

    def _room_hosts(self, name):
        for room in load_config().get("rooms", []):
            if room.get("name") == name:
                return list(room.get("bulbs", []))
        return []

    def createRoom(self, name, emoji, hosts):
        name = (name or "").strip()
        if not name:
            return
        cfg = load_config()
        rooms = cfg.setdefault("rooms", [])
        if any(room.get("name") == name for room in rooms):
            self._notify_q.put(("status", self._tr("room_exists", name=name)))
            return
        rooms.append({
            "id": new_id("room"),
            "name": name,
            "emoji": emoji or "🚪",
            "bulbs": [str(host) for host in hosts],
        })
        self._save_rooms(rooms)
        self._notify_q.put((
            "status", self._tr("room_created", name=name, n=len(hosts))
        ))

    def updateRoom(self, oldName, name, emoji, hosts):
        name = (name or "").strip()
        if not name:
            return
        cfg = load_config()
        rooms = cfg.setdefault("rooms", [])
        for room in rooms:
            if room.get("name") == oldName:
                room["name"] = name
                room["emoji"] = emoji or "🚪"
                room["bulbs"] = [str(host) for host in hosts]
                break
        else:
            rooms.append({
                "id": new_id("room"),
                "name": name,
                "emoji": emoji or "🚪",
                "bulbs": [str(host) for host in hosts],
            })
        self._save_rooms(rooms)
        self._notify_q.put(("status", self._tr("room_updated", name=name)))

    def deleteRoom(self, name):
        cfg = load_config()
        cfg["rooms"] = [
            room for room in cfg.get("rooms", []) if room.get("name") != name
        ]
        self._save_rooms(cfg["rooms"])
        self._notify_q.put(("status", self._tr("room_deleted", name=name)))

    def _room_rows(self, name):
        rows = []
        for host in self._room_hosts(name):
            row = self.model.find_row(host)
            if row >= 0:
                rows.append(row)
        return rows

    def roomSetPower(self, name, on):
        for row in self._room_rows(name):
            self._lights.setPower(row, on)

    def roomSetBrightness(self, name, value):
        for row in self._room_rows(name):
            self._lights.setBrightness(row, value)

    def roomSetColor(self, name, hexstr):
        for row in self._room_rows(name):
            self._lights.setColor(row, hexstr)

    def roomSetCt(self, name, kelvin):
        for row in self._room_rows(name):
            self._lights.setCt(row, kelvin)

    def roomSetFlow(self, name, on):
        for row in self._room_rows(name):
            self._lights.setFlow(row, on)
