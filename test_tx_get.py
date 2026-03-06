#!/usr/bin/env python3
"""Test blockchain.transaction.get verbose response from Fulcrum."""
import json, socket, sys

HOST = "127.0.0.1"
PORT = 50001
TXID = sys.argv[1] if len(sys.argv) > 1 else None

def electrum_request(method, params):
    req = json.dumps({"id": 1, "method": method, "params": params}) + "\n"
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(10)
        s.connect((HOST, PORT))
        s.sendall(req.encode())
        data = b""
        while b"\n" not in data:
            chunk = s.recv(65536)
            if not chunk:
                break
            data += chunk
    return json.loads(data.decode())

if not TXID:
    # Get server info first
    info = electrum_request("server.version", ["test", "1.4"])
    print("Server:", json.dumps(info, indent=2))
    sys.exit(0)

result = electrum_request("blockchain.transaction.get", [TXID, True])
print(json.dumps(result, indent=2))

# Check vout entries for spent_by
if "result" in result and isinstance(result["result"], dict):
    vouts = result["result"].get("vout", [])
    print(f"\n--- {len(vouts)} vout(s) ---")
    for vout in vouts:
        n = vout.get("n", "?")
        if "spent_by" in vout:
            sb = vout["spent_by"]
            print(f"  vout {n}: SPENT by {sb['txid']}:{sb['vin']}")
        else:
            print(f"  vout {n}: unspent (no spent_by field)")
