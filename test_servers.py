#!/usr/bin/env python3
import json, socket, ssl

chipnet_addrs = [
    'bchtest:qzfxpjt3xm2rfzhxsef6f296a0zavvk6ncx7f2cnw7',
    'bchtest:qrynfuk47hxqj4sgpt62v3yzzpnjw6l2hvnc4p897k',
]

chipnet_servers = [
    ('chipnet.bch.ninja', 50002),
    ('chipnet.imaginary.cash', 50002),
    ('chipnet.c3-soft.com', 64002),
]

# Mainnet: large history (>50k txs), should error with max_history=50000
mainnet_large = '1P3GQYtcWgZHrrJhUa4ctoQ3QoCU2F65nz'
# Mainnet: normal address (~62 txs), should succeed
mainnet_normal = 'bitcoincash:qp63uahgrxged4z5jswyt5dn5v3lzsem6cy4spdc2h'

local_server = ('127.0.0.1', 50001)

def query_ssl(host, port, method, params):
    ctx = ssl.create_default_context()
    sock = socket.create_connection((host, port), timeout=10)
    ssock = ctx.wrap_socket(sock, server_hostname=host)
    req = json.dumps({'jsonrpc': '2.0', 'method': method, 'params': params, 'id': 1}) + '\n'
    ssock.sendall(req.encode())
    data = b''
    while b'\n' not in data:
        data += ssock.recv(65536)
    ssock.close()
    return json.loads(data.decode())

def query_tcp(host, port, method, params):
    sock = socket.create_connection((host, port), timeout=30)
    req = json.dumps({'jsonrpc': '2.0', 'method': method, 'params': params, 'id': 1}) + '\n'
    sock.sendall(req.encode())
    data = b''
    while b'\n' not in data:
        chunk = sock.recv(65536)
        if not chunk:
            break
        data += chunk
    sock.close()
    return json.loads(data.decode())

def show(resp, label):
    if 'error' in resp:
        e = resp['error']
        print(f'    {label}: ERROR code={e["code"]} message="{e["message"]}"')
    else:
        r = resp.get('result')
        if isinstance(r, list):
            print(f'    {label}: {len(r)} items')
        elif isinstance(r, dict):
            print(f'    {label}: {r}')
        else:
            print(f'    {label}: {r}')

methods = [
    'blockchain.address.get_history',
    'blockchain.address.get_balance',
    'blockchain.address.listunspent',
]

print('=== Remote chipnet servers (unpatched - silent empty on large history) ===')
for addr in chipnet_addrs:
    print(f'\n  {addr}')
    for host, port in chipnet_servers:
        print(f'  [{host}]')
        for m in methods:
            try:
                show(query_ssl(host, port, m, [addr]), m.split('.')[-1])
            except Exception as e:
                print(f'    {m.split(".")[-1]}: connection error - {e}')

print('\n\n=== Local patched Fulcrum (max_history=50000) ===')

print(f'\n  {mainnet_large} (>50k txs - should error)')
print(f'  [localhost:50001]')
for m in methods:
    try:
        show(query_tcp(*local_server, m, [mainnet_large]), m.split('.')[-1])
    except Exception as e:
        print(f'    {m.split(".")[-1]}: connection error - {e}')

print(f'\n  {mainnet_normal} (~62 txs - should succeed)')
print(f'  [localhost:50001]')
for m in methods:
    try:
        show(query_tcp(*local_server, m, [mainnet_normal]), m.split('.')[-1])
    except Exception as e:
        print(f'    {m.split(".")[-1]}: connection error - {e}')
