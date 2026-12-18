"""Mock Yeelight multi-adresses : 127.0.0.1/2/3:55443, chacune avec son état.
Parle le protocole JSON-RPC (get_prop, set_*, toggle, start/stop_cf) + notifications props.
"""
import json, socket, threading

lock = threading.Lock()
servers = {}   # addr -> state dict
clients = {}   # addr -> [conns]

DEFAULT_STATE = {"power": "off", "bright": "100", "color_mode": "2", "ct": "4000",
                 "rgb": "16711680", "hue": "359", "sat": "100", "name": "", "model": "color", "fw_ver": "76",
                 "flowing": "0", "flow_params": "", "delayoff": "0"}


def broadcast(addr, params):
    with lock:
        cs = list(clients.get(addr, []))
    msg = (json.dumps({"method": "props", "params": params}) + "\r\n").encode()
    for c in cs:
        try:
            c.sendall(msg)
        except OSError:
            pass


def handle(addr, conn):
    with lock:
        clients.setdefault(addr, []).append(conn)
    buf = b""
    try:
        while True:
            data = conn.recv(4096)
            if not data:
                break
            buf += data
            while b"\r\n" in buf:
                line, buf = buf.split(b"\r\n", 1)
                if not line.strip():
                    continue
                req = json.loads(line.decode())
                rid, method, params = req["id"], req["method"], req.get("params", [])
                with lock:
                    st = servers[addr]
                if method == "get_prop":
                    res = [st.get(p, "") for p in params]
                    conn.sendall((json.dumps({"id": rid, "result": res}) + "\r\n").encode())
                elif method == "set_power":
                    st["power"] = params[0]; broadcast(addr, {"power": params[0]})
                    conn.sendall((json.dumps({"id": rid, "result": ["ok"]}) + "\r\n").encode())
                elif method == "set_bright":
                    st["bright"] = str(params[0]); broadcast(addr, {"bright": str(params[0])})
                    conn.sendall((json.dumps({"id": rid, "result": ["ok"]}) + "\r\n").encode())
                elif method == "set_rgb":
                    st["rgb"] = str(params[0]); st["color_mode"] = "2"
                    broadcast(addr, {"rgb": str(params[0]), "color_mode": "2"})
                    conn.sendall((json.dumps({"id": rid, "result": ["ok"]}) + "\r\n").encode())
                elif method == "set_hsv":
                    st["hue"], st["sat"], st["color_mode"] = str(params[0]), str(params[1]), "3"
                    broadcast(addr, {"hue": str(params[0]), "sat": str(params[1]), "color_mode": "3"})
                    conn.sendall((json.dumps({"id": rid, "result": ["ok"]}) + "\r\n").encode())
                elif method == "set_ct_abx":
                    st["ct"] = str(params[0]); st["color_mode"] = "1"
                    broadcast(addr, {"ct": str(params[0]), "color_mode": "1"})
                    conn.sendall((json.dumps({"id": rid, "result": ["ok"]}) + "\r\n").encode())
                elif method == "set_name":
                    st["name"] = params[0]
                    broadcast(addr, {"name": params[0]})
                    conn.sendall((json.dumps({"id": rid, "result": ["ok"]}) + "\r\n").encode())
                elif method == "start_cf":
                    st["flowing"] = "1"; st["power"] = "on"; st["flow_params"] = str(params[2]) if len(params) > 2 else ""
                    broadcast(addr, {"flowing": 1, "power": "on"})
                    conn.sendall((json.dumps({"id": rid, "result": ["ok"]}) + "\r\n").encode())
                elif method == "stop_cf":
                    st["flowing"] = "0"
                    broadcast(addr, {"flowing": 0})
                    conn.sendall((json.dumps({"id": rid, "result": ["ok"]}) + "\r\n").encode())
                elif method == "set_delayoff" and addr.endswith(".3"):
                    # simule un vieux firmware qui refuse la méthode
                    conn.sendall((json.dumps({"id": rid, "error": {"code": -32601, "message": "method not supported"}}) + "\r\n").encode())
                elif method == "set_delayoff":
                    st["delayoff"] = str(params[0])
                    broadcast(addr, {"delayoff": st["delayoff"]})
                    conn.sendall((json.dumps({"id": rid, "result": ["ok"]}) + "\r\n").encode())
                elif method == "toggle":
                    st["power"] = "off" if st["power"] == "on" else "on"
                    broadcast(addr, {"power": st["power"]})
                    conn.sendall((json.dumps({"id": rid, "result": ["ok"]}) + "\r\n").encode())
                else:
                    conn.sendall((json.dumps({"id": rid, "result": ["ok"]}) + "\r\n").encode())
    except OSError:
        pass
    finally:
        with lock:
            if conn in clients.get(addr, []):
                clients[addr].remove(conn)
        conn.close()


def serve(addr="127.0.0.1", port=55443, model="color"):
    with lock:
        st = dict(DEFAULT_STATE)
        st["model"] = model
        servers[addr] = st
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind((addr, port))
    s.listen(16)
    while True:
        c, _ = s.accept()
        threading.Thread(target=handle, args=(addr, c), daemon=True).start()


def serve_all(port=55443):
    for i, model in enumerate(["color", "colora", "strip6"], start=1):
        addr = f"127.0.0.{i}"
        threading.Thread(target=serve, args=(addr, port, model), daemon=True).start()


if __name__ == "__main__":
    serve_all()
    import time
    while True:
        time.sleep(3600)
