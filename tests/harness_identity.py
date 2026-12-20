#!/usr/bin/env python3
"""Régressions d'identité SSDP et de réconciliation des lampes (sans réseau)."""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import yeelume


def rec(ip, rid=None, name="Same"):
    return {"host": ip, "port": 55443, "yeelight_id": rid,
            "props": {"name": name, "model": "color", "fw_ver": "1"}}


def test_parse():
    parsed = yeelume._parse_ssdp_response(
        b"HTTP/1.1 200 OK\r\n"
        b"Location: yeelight://192.168.1.40:55443\r\n"
        b"ID: 0xABCDEF\r\nModel: color\r\nName: Same\r\n\r\n")
    assert parsed["host"] == "192.168.1.40"
    assert parsed["port"] == 55443
    assert parsed["yeelight_id"] == "0xabcdef"
    assert parsed["props"]["name"] == "Same"
    assert "id" not in parsed["props"] and "location" not in parsed["props"]
    assert yeelume.normalize_yeelight_id("ABCDEF") == "0xabcdef"


def test_id_migration_and_idempotence():
    cfg = {
        "bulbs": [
            {"ip": "10.0.0.1", "id": "local-a", "name": "Same", "yeelight_id": "0xaaa"},
            {"ip": "10.0.0.2", "id": "local-b", "name": "Same", "yeelight_id": "0xbbb"},
        ],
        "rooms": [{"name": "Room", "bulbs": ["10.0.0.1", "10.0.0.2"]}],
        "scenes": [],
    }
    result = yeelume.reconcile_bulbs(cfg, [rec("10.0.0.20", "0xAAA"), rec("10.0.0.21", "0xBBB")])
    by_id = {b["id"]: b for b in cfg["bulbs"]}
    assert len(cfg["bulbs"]) == 2
    assert by_id["local-a"]["ip"] == "10.0.0.20"
    assert by_id["local-b"]["ip"] == "10.0.0.21"
    assert by_id["local-a"]["yeelight_id"] == "0xaaa"
    assert by_id["local-b"]["yeelight_id"] == "0xbbb"
    assert cfg["rooms"][0]["bulbs"] == ["10.0.0.20", "10.0.0.21"]
    assert len(result["migrated"]) == 2 and not result["new_hosts"]
    before = json.dumps(cfg, sort_keys=True)
    result = yeelume.reconcile_bulbs(cfg, [rec("10.0.0.20", "0xaaa"), rec("10.0.0.21", "0xbbb")])
    assert not result["new_hosts"] and not result["migrated"]
    assert json.dumps(cfg, sort_keys=True) == before


def test_same_name_distinct_ids():
    cfg = {"bulbs": [], "rooms": [], "scenes": []}
    result = yeelume.reconcile_bulbs(cfg, [rec("10.0.0.1", "0xaaa"), rec("10.0.0.2", "0xbbb")])
    assert len(cfg["bulbs"]) == 2
    assert len({b["id"] for b in cfg["bulbs"]}) == 2
    assert {b["yeelight_id"] for b in cfg["bulbs"]} == {"0xaaa", "0xbbb"}
    assert len(result["dup_warn"]) == 1


def test_ip_fallback_and_no_name_migration():
    # À IP identique, une ancienne entrée sans ID matériel adopte le vrai ID.
    cfg = {"bulbs": [{"ip": "10.0.0.1", "id": "local-a", "name": "Bureau"}],
           "rooms": [{"name": "Room", "bulbs": ["10.0.0.1"]}], "scenes": []}
    result = yeelume.reconcile_bulbs(cfg, [rec("10.0.0.1", "0xaaa", "Bureau")])
    assert len(cfg["bulbs"]) == 1
    assert cfg["bulbs"][0]["ip"] == "10.0.0.1"
    assert cfg["bulbs"][0]["id"] == "local-a"
    assert cfg["bulbs"][0]["yeelight_id"] == "0xaaa"
    assert cfg["rooms"][0]["bulbs"] == ["10.0.0.1"]
    assert not result["migrated"] and not result["new_hosts"]

    # Un nom unique ne suffit plus : une nouvelle IP crée une nouvelle entrée.
    cfg = {"bulbs": [{"ip": "10.0.0.1", "id": "local-a", "name": "Bureau"}],
           "rooms": [{"name": "Room", "bulbs": ["10.0.0.1"]}], "scenes": []}
    result = yeelume.reconcile_bulbs(cfg, [rec("10.0.0.9", "0xaaa", "Bureau")])
    assert len(cfg["bulbs"]) == 2
    old = next(b for b in cfg["bulbs"] if b["id"] == "local-a")
    new = next(b for b in cfg["bulbs"] if b["ip"] == "10.0.0.9")
    assert old["ip"] == "10.0.0.1" and "yeelight_id" not in old
    assert new["id"] != "local-a" and new["yeelight_id"] == "0xaaa"
    assert cfg["rooms"][0]["bulbs"] == ["10.0.0.1"]
    assert not result["migrated"] and result["new_hosts"] == ["10.0.0.9"]

    # L'ID matériel migre toujours, et fige l'ID local avant le changement d'IP.
    cfg = {"bulbs": [{"ip": "10.0.0.1", "name": "NoLocal", "yeelight_id": "0xddd"}],
           "rooms": [], "scenes": []}
    yeelume.reconcile_bulbs(cfg, [rec("10.0.0.9", "0xddd", "NoLocal")])
    assert len(cfg["bulbs"]) == 1
    assert cfg["bulbs"][0]["id"] == "bulb:10.0.0.1"
    assert cfg["bulbs"][0]["ip"] == "10.0.0.9"

    # Les noms ambigus ne déclenchent évidemment aucune migration non plus.
    cfg = {"bulbs": [
        {"ip": "10.0.0.1", "id": "local-a", "name": "Same"},
        {"ip": "10.0.0.2", "id": "local-b", "name": "Same"},
    ], "rooms": [], "scenes": []}
    result = yeelume.reconcile_bulbs(cfg, [rec("10.0.0.9", None, "Same")])
    assert len(cfg["bulbs"]) == 3 and not result["migrated"]


def test_conflicts():
    cfg = {"bulbs": [{"ip": "10.0.0.1", "id": "local-a", "name": "A", "yeelight_id": "0xaaa"}],
           "rooms": [], "scenes": []}
    result = yeelume.reconcile_bulbs(cfg, [rec("10.0.0.1", "0xbbb", "B")])
    assert len(cfg["bulbs"]) == 1 and cfg["bulbs"][0]["yeelight_id"] == "0xaaa"
    assert any(c["type"] == "identity" for c in result["conflicts"])

    cfg = {"bulbs": [{"ip": "10.0.0.1", "id": "local-a", "name": "A", "yeelight_id": "0xaaa"}],
           "rooms": [], "scenes": []}
    result = yeelume.reconcile_bulbs(cfg, [rec("10.0.0.1", "0xaaa", "A"), rec("10.0.0.2", "0xaaa", "A")])
    assert len(cfg["bulbs"]) == 1 and cfg["bulbs"][0]["ip"] == "10.0.0.1"
    assert any(c["type"] == "id" for c in result["conflicts"])
    assert not result["new_hosts"]

    # Une migration ne doit pas écraser une autre entrée qui occupe l'IP cible.
    cfg = {"bulbs": [
        {"ip": "10.0.0.1", "id": "local-a", "name": "A", "yeelight_id": "0xaaa"},
        {"ip": "10.0.0.2", "id": "local-b", "name": "B", "yeelight_id": "0xbbb"},
    ], "rooms": [], "scenes": []}
    result = yeelume.reconcile_bulbs(cfg, [rec("10.0.0.2", "0xaaa", "A")])
    assert [b["ip"] for b in cfg["bulbs"]] == ["10.0.0.1", "10.0.0.2"]
    assert any(c["type"] == "ip_collision" for c in result["conflicts"])

    # Une IP source dupliquée ne doit pas produire deux migrations incompatibles.
    cfg = {"bulbs": [
        {"ip": "10.0.0.1", "id": "local-a", "name": "A", "yeelight_id": "0xaaa"},
        {"ip": "10.0.0.1", "id": "local-b", "name": "B", "yeelight_id": "0xbbb"},
    ], "rooms": [], "scenes": []}
    result = yeelume.reconcile_bulbs(cfg, [rec("10.0.0.8", "0xaaa", "A"), rec("10.0.0.9", "0xbbb", "B")])
    assert not result["migrated"] and not result["new_hosts"]
    assert any(c["type"] == "source_ip" for c in result["conflicts"])


def test_ip_swap():
    cfg = {"bulbs": [
        {"ip": "10.0.0.1", "id": "local-a", "name": "A", "yeelight_id": "0xaaa"},
        {"ip": "10.0.0.2", "id": "local-b", "name": "B", "yeelight_id": "0xbbb"},
    ], "rooms": [{"name": "Room", "bulbs": ["10.0.0.1", "10.0.0.2"]}], "scenes": []}
    yeelume.reconcile_bulbs(cfg, [rec("10.0.0.2", "0xaaa", "A"), rec("10.0.0.1", "0xbbb", "B")])
    by_id = {b["id"]: b for b in cfg["bulbs"]}
    assert by_id["local-a"]["ip"] == "10.0.0.2"
    assert by_id["local-b"]["ip"] == "10.0.0.1"
    assert cfg["rooms"][0]["bulbs"] == ["10.0.0.2", "10.0.0.1"]


def test_config_roundtrip():
    tmp = tempfile.mkdtemp(prefix="yl-identity-config-")
    old_dir, old_path = yeelume.CONFIG_DIR, yeelume.CONFIG_PATH
    try:
        yeelume.CONFIG_DIR = tmp
        yeelume.CONFIG_PATH = os.path.join(tmp, "config.json")
        yeelume.save_config({
            "bulbs": [{"ip": "10.0.0.1", "id": "local-a", "name": "A",
                       "yeelight_id": "0xABC"}],
            "rooms": [], "scenes": [],
        })
        loaded = yeelume.load_config()
        assert loaded["bulbs"][0]["id"] == "local-a"
        assert loaded["bulbs"][0]["yeelight_id"] == "0xabc"
    finally:
        yeelume.CONFIG_DIR, yeelume.CONFIG_PATH = old_dir, old_path


def main():
    for test in (test_parse, test_id_migration_and_idempotence, test_same_name_distinct_ids,
                 test_ip_fallback_and_no_name_migration, test_conflicts,
                 test_ip_swap, test_config_roundtrip):
        test()
        print(f"PASS {test.__name__}")
    print("ALL IDENTITY TESTS PASSED")


if __name__ == "__main__":
    main()
