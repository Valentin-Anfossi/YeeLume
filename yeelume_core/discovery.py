"""SSDP/TCP discovery and hardware-identity reconciliation."""

import concurrent.futures
import ipaddress
import os
import socket
import time
from urllib.parse import urlparse

from .identity import new_id, normalize_yeelight_id
from .protocol import Bulb, CommandSuperseded, DEFAULT_PORT, call_background


SSDP_PORT = 1982
SSDP_GROUP = "239.255.255.250"
try:
    SSDP_TIMEOUT = max(0.0, float(os.environ.get("YEELUME_SSDP_TIMEOUT", "1")))
except ValueError:
    SSDP_TIMEOUT = 1.0


def local_ipv4s():
    ips = set()
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        ips.add(s.getsockname()[0])
    except OSError:
        pass
    finally:
        s.close()
    if not ips:
        try:
            import subprocess
            for tok in subprocess.check_output(["hostname", "-I"], text=True).split():
                if ":" not in tok:
                    ips.add(tok)
        except Exception:
            pass
    return sorted(ips)


def default_subnets():
    env = os.environ.get("YEELUME_SUBNETS")
    if env:
        return [s.strip() for s in env.split(",") if s.strip()]
    subs = []
    for ip in local_ipv4s():
        subs.append(str(ipaddress.ip_network(ip + "/24", strict=False)))
    return subs or ["192.168.1.0/24"]


def _parse_ssdp_response(data, default_port=DEFAULT_PORT):
    """Convertit une réponse Yeelight SSDP en enregistrement de discovery."""
    try:
        text = data.decode("utf-8", "replace")
    except (AttributeError, UnicodeDecodeError):
        return None
    headers = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, value = line.split(":", 1)
        headers[key.strip().lower()] = value.strip()
    location = headers.get("location", "")
    try:
        parsed = urlparse(location)
        if parsed.scheme.lower() != "yeelight" or not parsed.hostname:
            return None
        port = parsed.port or default_port
    except ValueError:
        return None
    # Les en-têtes de transport ne sont pas des propriétés de la lampe.
    ignored = {"id", "location", "cache-control", "date", "ext", "server"}
    props = {k: v for k, v in headers.items() if k not in ignored}
    return {
        "host": parsed.hostname,
        "port": port,
        "yeelight_id": normalize_yeelight_id(headers.get("id")),
        "props": props,
    }


def discover_ssdp(timeout=SSDP_TIMEOUT, port=SSDP_PORT, group=SSDP_GROUP,
                  interface=None):
    """Découvre les lampes par SSDP et retourne leurs métadonnées, dont l'ID réel.

    Le multicast peut être filtré ou absent sur certaines interfaces : dans ce
    cas on retourne simplement une liste vide et le scan TCP reste utilisable.
    ``group``/``interface`` sont surtout utiles aux tests et aux machines multi-hômes.
    """
    if timeout <= 0:
        return []
    records = []
    sock = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1)
            if interface:
                sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF,
                                socket.inet_aton(interface))
        except OSError:
            # Ces options sont utiles mais pas indispensables à la réception.
            pass
        sock.bind(("", 0))
        request = (
            "M-SEARCH * HTTP/1.1\r\n"
            f"HOST: {group}:{port}\r\n"
            "MAN: \"ssdp:discover\"\r\n"
            "ST: wifi_bulb\r\n\r\n"
        ).encode("ascii")
        sock.sendto(request, (group, port))
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            sock.settimeout(min(0.2, remaining))
            try:
                data, _addr = sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                break
            record = _parse_ssdp_response(data, default_port=port)
            if record is not None:
                records.append(record)
    except OSError:
        # Pas de route multicast, socket refusé, etc. : le TCP prend le relais.
        pass
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
    # Une lampe répond souvent plusieurs fois pendant la fenêtre d'écoute.
    by_endpoint = {(r["host"], r["port"]): r for r in records}
    return [by_endpoint[key] for key in sorted(by_endpoint)]


def scan_hosts(subnets, port=DEFAULT_PORT, timeout=1.0, workers=64):
    """Retourne les IP du (des) sous-réseau(x) qui ont le port Yeelight ouvert."""
    hosts = []
    for sub in subnets:
        net = ipaddress.ip_network(sub)
        hosts.extend(str(h) for h in net.hosts())

    def check(ip):
        for _attempt in (1, 2):   # une lampe occupée peut rater le 1er handshake
            try:
                s = socket.create_connection((ip, port), timeout=timeout)
                s.close()
                return ip
            except OSError:
                continue
        return None

    found = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        for r in ex.map(check, hosts):
            if r:
                found.append(r)
    return found


def discover(subnets="auto", port=DEFAULT_PORT, probe_timeout=2.5,
             ssdp_timeout=None):
    """Découvre les lampes en SSDP + TCP et retourne des objets ``Bulb``.

    Le SSDP fournit le vrai ``yeelight_id`` et peut signaler une lampe dont le
    port TCP est momentanément injoignable. Dans ce cas l'objet est hors ligne,
    mais ses métadonnées restent disponibles pour la réconciliation de config.
    Le scan TCP historique reste le fallback si le multicast ne répond pas.
    """
    if subnets in (None, "auto"):
        subnets = default_subnets()
    if ssdp_timeout is None:
        ssdp_timeout = SSDP_TIMEOUT
    ssdp_records = discover_ssdp(timeout=ssdp_timeout) if ssdp_timeout > 0 else []
    by_host = {}
    for record in ssdp_records:
        by_host.setdefault(record["host"], []).append(record)
    tcp_hosts = scan_hosts(subnets, port=port)
    hosts = list(dict.fromkeys(list(tcp_hosts) + [r["host"] for r in ssdp_records]))

    def probe(host):
        records = sorted(by_host.get(host, []),
                         key=lambda r: (not bool(r.get("yeelight_id")), r.get("port", port)))
        fallback = None

        def with_ssdp(b, res=None):
            if res:
                b.props.update(res)
            if records:
                b._apply_discovery(records[0])
            # Conserver les éventuelles réponses contradictoires pour que la
            # réconciliation puisse les signaler au lieu de les fusionner.
            return [b] + [Bulb.from_discovery(r, port) for r in records[1:]]

        for _attempt in (1, 2):   # retry : une lampe peut être lente à répondre
            b = None
            try:
                b = Bulb(host, port=port, timeout=probe_timeout)
                with call_background():
                    res = b.get_props(["model", "name", "fw_ver"])
                if res.get("model"):
                    if fallback is not None and fallback[0] is not b:
                        fallback[0].close()
                    return with_ssdp(b, res)
                # port ouvert mais pas de model : on garde quand même la lampe
                if fallback is None:
                    fallback = (b, res)
                else:
                    b.close()
            except CommandSuperseded:
                # Ne pas réessayer une sonde remplacée par une commande plus
                # récente. Si le port était ouvert, conserver tout de même l'hôte.
                if b is not None:
                    if fallback is None:
                        fallback = (b, {})
                    elif b is not fallback[0]:
                        b.close()
                break
            except Exception:
                if b is not None and (fallback is None or b is not fallback[0]):
                    try:
                        b.close()
                    except OSError:
                        pass
        if fallback is not None:
            b, res = fallback
            return with_ssdp(b, res)
        if records:
            return [Bulb.from_discovery(r, port) for r in records]
        return []

    bulbs = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(16, max(1, len(hosts)))) as ex:
        for found in ex.map(probe, hosts):
            bulbs.extend(found)
    return bulbs


def _discovery_record(item):
    """Normalise un Bulb ou un enregistrement SSDP pour la réconciliation."""
    if isinstance(item, dict):
        ip = item.get("ip") or item.get("host") or ""
        props = item.get("props")
        if props is None:
            props = {k: v for k, v in item.items()
                     if k not in {"ip", "host", "port", "yeelight_id"}}
        rid = item.get("yeelight_id")
        name = item.get("name") or props.get("name")
        port = item.get("port") or DEFAULT_PORT
    else:
        ip = getattr(item, "host", "")
        props = getattr(item, "props", {}) or {}
        rid = getattr(item, "yeelight_id", None)
        name = props.get("name")
        port = getattr(item, "port", DEFAULT_PORT)
    return {
        "ip": str(ip),
        "port": port,
        "name": name,
        "yeelight_id": normalize_yeelight_id(rid),
        "props": dict(props),
    }


def _merge_discovery_records(found):
    """Déduplique les réponses et isole les contradictions d'identité."""
    by_ip = {}
    for item in found:
        record = _discovery_record(item)
        if record["ip"]:
            by_ip.setdefault(record["ip"], []).append(record)
    records = []
    conflicts = []
    for ip in sorted(by_ip):
        group = by_ip[ip]
        ids = sorted({r["yeelight_id"] for r in group if r["yeelight_id"]})
        if len(ids) > 1:
            conflicts.append({
                "type": "ip", "ip": ip, "ids": ids,
                "detail": f"IP {ip}: {', '.join(ids)}",
            })
            continue
        merged = {
            "ip": ip, "port": group[0]["port"], "name": None,
            "yeelight_id": ids[0] if ids else None, "props": {},
        }
        for record in group:
            if not merged["name"] and record["name"]:
                merged["name"] = record["name"]
            for key, value in record["props"].items():
                if key not in merged["props"] or merged["props"][key] in (None, ""):
                    merged["props"][key] = value
        records.append(merged)
    by_id = {}
    for record in records:
        if record["yeelight_id"]:
            by_id.setdefault(record["yeelight_id"], []).append(record)
    conflicted_ids = set()
    for rid, group in by_id.items():
        ips = sorted({r["ip"] for r in group})
        if len(ips) > 1:
            conflicted_ids.add(rid)
            conflicts.append({
                "type": "id", "id": rid, "ips": ips,
                "detail": f"ID {rid}: {', '.join(ips)}",
            })
    return [r for r in records if r["yeelight_id"] not in conflicted_ids], conflicts


def reconcile_bulbs(cfg, found):
    """Réconcilie les lampes par ID matériel, puis par IP uniquement.

    ``bulbs[].id`` reste l'ID local utilisé par les scenes. ``yeelight_id`` est
    l'ID SSDP réel. Les noms ne servent jamais à migrer une entrée. Les entrées
    non retrouvées restent dans la config hors ligne. La fonction met à jour
    ``cfg`` et retourne les migrations/avertissements.
    """
    records, conflicts = _merge_discovery_records(found)
    existing = [dict(raw) if isinstance(raw, dict) else {"ip": str(raw)}
                for raw in cfg.get("bulbs", [])]
    for i, raw in enumerate(existing):
        # Stabiliser l'ID local avant tout changement d'IP, même si l'appelant
        # n'a pas déjà passé par normalize_config().
        raw["id"] = str(raw.get("id") or f"bulb:{raw.get('ip', i)}")
    existing_ids = [normalize_yeelight_id(raw.get("yeelight_id")) for raw in existing]
    unused = set(range(len(existing)))
    assignments = {}                 # index found -> index existing
    blocked = set()                  # found à ne pas créer/migrer automatiquement

    def name_key(value):
        return str(value or "").strip().casefold()

    # 1. L'ID matériel est la seule correspondance qui prime sur l'IP.
    for fi, record in enumerate(records):
        rid = record["yeelight_id"]
        if not rid:
            continue
        candidates = [i for i in unused if existing_ids[i] == rid]
        if len(candidates) == 1:
            i = candidates[0]
            assignments[fi] = i
            unused.remove(i)
        elif len(candidates) > 1:
            blocked.add(fi)
            conflicts.append({
                "type": "config_id", "id": rid,
                "detail": f"ID {rid} présent plusieurs fois dans la config",
            })

    # 2. Fallback IP, utile aux anciennes configs sans ID matériel.
    for fi, record in enumerate(records):
        if fi in assignments or fi in blocked:
            continue
        candidates = [i for i in unused if str(existing[i].get("ip") or "") == record["ip"]]
        if len(candidates) == 1:
            i = candidates[0]
            old_rid = existing_ids[i]
            new_rid = record["yeelight_id"]
            if old_rid and new_rid and old_rid != new_rid:
                blocked.add(fi)
                conflicts.append({
                    "type": "identity", "ip": record["ip"],
                    "old_id": old_rid, "new_id": new_rid,
                    "detail": f"IP {record['ip']}: {old_rid} ≠ {new_rid}",
                })
                continue
            assignments[fi] = i
            unused.remove(i)
        elif len(candidates) > 1:
            blocked.add(fi)
            conflicts.append({
                "type": "config_ip", "ip": record["ip"],
                "detail": f"IP {record['ip']} présente plusieurs fois dans la config",
            })

    # Une IP source dupliquée dans la config ne doit pas produire deux
    # migrations incompatibles (et donc une room ambiguë).
    source_groups = {}
    for fi, i in assignments.items():
        source_ip = str(existing[i].get("ip") or "")
        if source_ip:
            source_groups.setdefault(source_ip, []).append(fi)
    for source_ip, found_indices in source_groups.items():
        if len(found_indices) > 1:
            for fi in found_indices:
                assignments.pop(fi, None)
                blocked.add(fi)
            conflicts.append({
                "type": "source_ip", "ip": source_ip,
                "detail": f"Ancienne IP {source_ip} avec plusieurs destinations",
            })

    # Ne jamais laisser deux entrées revendiquer la même IP après une migration.
    changed = True
    while changed:
        changed = False
        assigned_existing = set(assignments.values())
        for fi, i in list(assignments.items()):
            target_ip = records[fi]["ip"]
            collision = next((j for j in range(len(existing))
                              if j not in assigned_existing
                              and str(existing[j].get("ip") or "") == target_ip), None)
            if collision is not None:
                del assignments[fi]
                blocked.add(fi)
                conflicts.append({
                    "type": "ip_collision", "ip": target_ip,
                    "detail": f"IP {target_ip} déjà attribuée à une autre entrée",
                })
                changed = True
                break

    assigned_by_existing = {i: fi for fi, i in assignments.items()}
    merged = []
    migrated = []
    ip_changes = {}
    for i, old in enumerate(existing):
        fi = assigned_by_existing.get(i)
        if fi is None:
            merged.append(old)
            continue
        record = records[fi]
        new = dict(old)
        old_ip = str(old.get("ip") or "")
        new_ip = record["ip"]
        new["ip"] = new_ip
        rid = record["yeelight_id"] or existing_ids[i]
        if rid:
            new["yeelight_id"] = rid
        else:
            new.pop("yeelight_id", None)
        if not name_key(new.get("name")):
            new["name"] = record["name"] or new_ip
        merged.append(new)
        if old_ip and old_ip != new_ip:
            if old_ip in ip_changes and ip_changes[old_ip] != new_ip:
                conflicts.append({
                    "type": "source_ip", "ip": old_ip,
                    "detail": f"Ancienne IP {old_ip} avec plusieurs destinations",
                })
            else:
                ip_changes[old_ip] = new_ip
            migrated.append((new.get("name") or new_ip, old_ip, new_ip))

    new_hosts = []
    for fi, record in enumerate(records):
        if fi in assignments or fi in blocked:
            continue
        if any(str(entry.get("ip") or "") == record["ip"] for entry in merged):
            blocked.add(fi)
            conflicts.append({
                "type": "ip_collision", "ip": record["ip"],
                "detail": f"IP {record['ip']} déjà attribuée à une autre entrée",
            })
            continue
        entry = {
            "ip": record["ip"],
            "id": new_id("bulb"),
            "name": record["name"] or record["ip"],
        }
        if record["yeelight_id"]:
            entry["yeelight_id"] = record["yeelight_id"]
        merged.append(entry)
        new_hosts.append(record["ip"])

    # Appliquer tous les changements d'IP simultanément (utile en cas d'échange).
    for room in cfg.get("rooms", []):
        room["bulbs"] = [ip_changes.get(host, host) for host in room.get("bulbs", [])]
    cfg["bulbs"] = merged

    dup_warn = []
    seen = {}
    for entry in merged:
        key = name_key(entry.get("name"))
        if not key:
            continue
        if key in seen:
            dup_warn.append((entry.get("name"), seen[key], entry.get("ip")))
        else:
            seen[key] = entry.get("ip")
    return {
        "migrated": migrated,
        "new_hosts": new_hosts,
        "dup_warn": dup_warn,
        "conflicts": conflicts,
        "found_hosts": [record["ip"] for record in records],
    }
