#!/usr/bin/env python3
"""Exercise a published Linux Miningcore build with two private Bitcoin Gold Core nodes."""

import argparse
import base64
import ctypes
import decimal
import hashlib
import itertools
import json
import os
from pathlib import Path
import secrets
import socket
import struct
import subprocess
import tempfile
import time
import urllib.error
import urllib.request


# Bitcoin Gold mainnet block 536200, the first block mined with Equihash-BTG 144,5.
HISTORICAL_HEADER = bytes.fromhex(
    "000000200461e63617067a00edc08edcd516a12aaa4e2522cbe032b179d56c4a00000000"
    "6238269132bfaede1f94ba29831b095852604ce3ff4d3eb13e591f66fe863ef3"
    "882e080000000000000000000000000000000000000000000000000000000000"
    "bef13b5bed5b281d20000018000000000000000018000021bb450000000000000000000000000003"
    "640baa66d1833b5965d3d6dfd812fea004338401cd532d3583d4115d15797c80d2dfe173e8fda20"
    "e7097622dba14bab9ddba411e47a977f54c0d5d1fb004c4433918ae8479e6c4d3fdbe614b50f77"
    "0aff568f23ef89ec05a6534b9d36f1e2eb63d8bb25d47"
)


def sha256d(data):
    return hashlib.sha256(hashlib.sha256(data).digest()).digest()


def replay_mainnet(directory):
    assert sha256d(HISTORICAL_HEADER)[::-1].hex() == "00000008d7bf917fd958facc068bbe1ddae65a03f67b463adada2ee1cb9ea16f"
    prefix, size, solution = HISTORICAL_HEADER[:140], HISTORICAL_HEADER[140], HISTORICAL_HEADER[141:]
    assert size == len(solution) == 100
    library = ctypes.CDLL(str(directory / "libmultihash.so"))
    verify = library.equihash_verify_144_5_export
    verify.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p]
    verify.restype = ctypes.c_bool
    assert verify(prefix, len(prefix), solution, size, b"BgoldPoW")
    assert not verify(prefix, len(prefix), solution, size, b"ZcashPoW")
    print("Verified mainnet block 536200 with the packaged native library", flush=True)


def solutions96(header):
    """Small independent Wagner solver for regtest's five rounds of 16-bit collisions."""
    base = hashlib.blake2b(header, digest_size=60, person=b"BgoldPoW" + struct.pack("<II", 96, 5))
    rows = []
    for start in range(0, 1 << 17, 5):
        state = base.copy()
        state.update(struct.pack("<I", start // 5))
        digest = state.digest()
        for offset in range(min(5, (1 << 17) - start)):
            value = int.from_bytes(digest[12 * offset:12 * (offset + 1)], "big")
            rows.append((value, (start + offset,)))
    for remaining in (96, 80, 64, 48, 32):
        buckets = {}
        for value, indices in rows:
            key = value if remaining == 32 else value >> (remaining - 16)
            buckets.setdefault(key, []).append((value, indices))
        rows = []
        for bucket in buckets.values():
            for (left, a), (right, b) in itertools.combinations(bucket, 2):
                if set(a).isdisjoint(b):
                    rows.append((left ^ right, a + b if a[0] < b[0] else b + a))
    for _, indices in rows:
        packed = 0
        for index in indices:
            packed = (packed << 17) | index
        yield packed.to_bytes(68, "big")


def unused_ports(count):
    listeners = []
    try:
        for _ in range(count):
            sock = socket.socket()
            listeners.append(sock)
            sock.bind(("127.0.0.1", 0))
        return [sock.getsockname()[1] for sock in listeners]
    finally:
        for sock in listeners:
            sock.close()


def wait_for(predicate, seconds=90):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = predicate()
        if result:
            return result
        time.sleep(0.2)
    raise TimeoutError("Timed out waiting for " + predicate.__name__)


class Node:
    def __init__(self, binary, directory, rpc_port, peer_port, password):
        directory.mkdir()
        self.rpc_port = rpc_port
        self.auth = base64.b64encode(f"pooltest:{password}".encode()).decode()
        self.process = subprocess.Popen([
            str(binary), "-regtest", "-server", f"-datadir={directory}",
            f"-rpcport={rpc_port}", "-rpcuser=pooltest", f"-rpcpassword={password}",
            f"-port={peer_port}", f"-bind=127.0.0.1:{peer_port}", "-listen=1",
            "-dnsseed=0", "-connect=0", "-listenonion=0", "-discover=0", "-fallbackfee=0.0001",
        ], stdout=subprocess.DEVNULL)

    def rpc(self, method, *params):
        body = json.dumps(dict(jsonrpc="1.0", id=1, method=method, params=params)).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{self.rpc_port}/", data=body,
                                     headers={"Authorization": "Basic " + self.auth, "Content-Type": "application/json"})
        try:
            response = urllib.request.urlopen(req, timeout=180)
        except urllib.error.HTTPError as exc:
            response = exc
        with response:
            result = json.load(response, parse_float=decimal.Decimal)
        if result["error"]:
            raise RuntimeError(result["error"])
        return result["result"]

    def ready(self):
        if self.process.poll() is not None:
            raise RuntimeError(f"BTG node exited with code {self.process.returncode}")
        try:
            return self.rpc("getblockchaininfo")["chain"] == "regtest"
        except (OSError, RuntimeError):
            return False


def mine_job(sock, node, user):
    stream = sock.makefile("rwb")

    def send(identifier, method, params):
        stream.write(json.dumps(dict(id=identifier, method=method, params=params)).encode() + b"\n")
        stream.flush()

    def receive():
        line = stream.readline()
        if not line:
            raise RuntimeError("Pool closed the Stratum connection")
        return json.loads(line)

    def response(identifier):
        while True:
            message = receive()
            if message.get("id") == identifier:
                assert message.get("error") is None, message.get("error")
                return message["result"]

    send(1, "mining.subscribe", ["BTG-regtest/1"])
    extra = bytes.fromhex(response(1)[1])
    send(2, "mining.authorize", [user, "x"])
    assert response(2) is True
    template = node.rpc("getblocktemplate", {"rules": ["segwit"]})
    job = None
    share_target = None
    while job is None or share_target is None:
        message = receive()
        if (message.get("method") == "mining.notify" and
                bytes.fromhex(message["params"][2])[::-1].hex() == template["previousblockhash"]):
            job = message["params"]
        elif message.get("method") == "mining.set_target":
            share_target = int(message["params"][0], 16)
    job_id, version, previous, root, reserved, timestamp, bits, _ = job
    assert (template["equihashn"], template["equihashk"]) == (96, 5)
    assert reserved == struct.pack("<I", template["height"]).hex() + "00" * 28
    assert bytes.fromhex(previous)[::-1].hex() == template["previousblockhash"]
    network_target = int(template["target"], 16)
    assert share_target > network_target
    header = bytes.fromhex(version + previous + root + reserved + timestamp + bits)
    proofs = {}
    for attempt in range(128):
        suffix = attempt.to_bytes(32 - len(extra), "little")
        prefix = header + extra + suffix
        for solution in solutions96(prefix):
            wire = bytes([len(solution)]) + solution
            block_hash = sha256d(prefix + wire)[::-1].hex()
            value = int(block_hash, 16)
            if value <= share_target:
                proofs[value <= network_target] = (suffix.hex(), wire.hex(), block_hash)
        if len(proofs) == 2:
            break
    assert len(proofs) == 2, "Expected an ordinary share and a block candidate"
    for identifier, candidate in ((3, False), (4, True)):
        suffix, proof, block_hash = proofs[candidate]
        send(identifier, "mining.submit", [user, job_id, timestamp, suffix, proof])
        assert response(identifier) is True
        if not candidate:
            assert node.rpc("getbestblockhash") == template["previousblockhash"]
    assert node.rpc("getbestblockhash") == block_hash
    return node.rpc("getblock", block_hash, 2), template


def check_payouts(database, pool_id, node, peer, funding, miner, stratum, block):
    def rows(sql):
        return subprocess.check_output(
            ["psql", "-XAt", "-v", "ON_ERROR_STOP=1", "-h", "127.0.0.1", "-U", "miningcore",
             "-d", database, "-c", sql], text=True).strip().splitlines()

    def status(block_hash):
        return rows(f"SELECT status FROM blocks WHERE poolid='{pool_id}' AND hash='{block_hash}'")

    wait_for(lambda: status(block["hash"]) == ["pending"])
    with socket.create_connection(("127.0.0.1", stratum), timeout=60) as sock:
        stale, _ = mine_job(sock, node, miner + ".regtest")
    wait_for(lambda: peer.rpc("getbestblockhash") == stale["hash"])
    wait_for(lambda: status(stale["hash"]) == ["pending"])
    peer.rpc("invalidateblock", stale["hash"])
    node.rpc("invalidateblock", stale["hash"])
    assert node.rpc("getbestblockhash") == block["hash"]
    print("Maturing the pool reward and reconciling the stale block", flush=True)
    node.rpc("generatetoaddress", 101, funding)
    wait_for(lambda: status(block["hash"]) == ["confirmed"], seconds=150)
    wait_for(lambda: status(stale["hash"]) == ["orphaned"], seconds=150)
    payment_query = f"SELECT transactionconfirmationdata,amount FROM payments WHERE poolid='{pool_id}' AND address='{miner}'"
    payments = wait_for(lambda: rows(payment_query), seconds=120)
    assert len(payments) == 1
    txid, amount = payments[0].split("|")
    node.rpc("generatetoaddress", 1, funding)
    wait_for(lambda: peer.rpc("getbestblockhash") == node.rpc("getbestblockhash"))
    received = peer.rpc("gettransaction", txid)
    assert received["confirmations"] > 0
    assert 0 < received["amount"] < decimal.Decimal(amount)  # miner pays the wallet fee
    assert len(rows(f"SELECT id FROM payments WHERE poolid='{pool_id}'")) == 1
    return dict(payment=txid, miner_received=str(received["amount"]), orphan=stale["hash"])


def exercise(args, directory):
    rpc_port, p2p, peer_rpc, peer_p2p, stratum = unused_ports(5)
    password = secrets.token_hex(24)
    processes = []
    try:
        node = Node(args.bgoldd, directory / "node", rpc_port, p2p, password)
        processes.append(node.process)
        peer = Node(args.bgoldd, directory / "peer", peer_rpc, peer_p2p, password)
        processes.append(peer.process)
        wait_for(node.ready)
        wait_for(peer.ready)
        node.rpc("addnode", f"127.0.0.1:{peer_p2p}", "onetry")
        wait_for(lambda: node.rpc("getconnectioncount") > 0)
        if not node.rpc("listwallets"):
            node.rpc("createwallet", "pooltest")
        if not peer.rpc("listwallets"):
            peer.rpc("createwallet", "minertest")
        funding = node.rpc("getnewaddress", "", "bech32")
        pool_address = node.rpc("getnewaddress", "", args.address_type)
        miner = peer.rpc("getnewaddress", "", "bech32")
        print("Building private regtest chain", flush=True)
        for count in [100] * 20 + [9]:
            assert len(node.rpc("generatetoaddress", count, funding)) == count
        txid = node.rpc("sendtoaddress", miner, 0.001)
        def template_with_spend():
            template = node.rpc("getblocktemplate", {"rules": ["segwit"]})
            if any(tx["txid"] == txid for tx in template["transactions"]):
                return template
            return None

        template = wait_for(template_with_spend)
        assert template["default_witness_commitment"]
        config = json.loads(args.example.read_text())
        pool = config["pools"][0]
        if args.postgres_database:
            config["persistence"]["postgres"].update(database=args.postgres_database, password=os.environ["PGPASSWORD"])
            config["paymentProcessing"].update(enabled=True, interval=3)
            pool["id"] = "btg-" + secrets.token_hex(6)
            pool["paymentProcessing"].update(enabled=True, minimumPayment=0.0001, minersPayTxFees=True,
                                             payoutSchemeConfig={"factor": 1.0})
        else:
            config.pop("persistence", None)
        pool["address"] = pool_address
        pool["ports"] = {str(stratum): {"listenAddress": "127.0.0.1", "difficulty": 1 / 8192}}
        pool["daemons"] = [dict(host="127.0.0.1", port=rpc_port, user="pooltest", password=password)]
        config["shareRecoveryFile"] = str(directory / "recovery.txt")
        config_file = directory / "pool.json"
        config_file.write_text(json.dumps(config))
        with (directory / "pool.log").open("w") as log:
            process = subprocess.Popen([str(args.pool), "-c", str(config_file)], cwd=args.pool.parent,
                                       stdout=log, stderr=subprocess.STDOUT)
            processes.append(process)

            def connect():
                if process.poll() is not None:
                    raise RuntimeError(f"Miningcore exited with code {process.returncode}")
                try:
                    return socket.create_connection(("127.0.0.1", stratum), timeout=1)
                except OSError:
                    return None

            with wait_for(connect) as sock:
                sock.settimeout(60)
                block, template = mine_job(sock, node, miner + ".regtest")
        coinbase = block["tx"][0]
        assert any(tx["txid"] == txid and tx["hash"] != txid for tx in block["tx"][1:])
        assert coinbase["txid"] != coinbase["hash"]
        # Some Core versions omit witness items from verbose coinbase inputs.
        raw = bytes.fromhex(node.rpc("getrawtransaction", coinbase["txid"], False, block["hash"]))
        assert sha256d(raw)[::-1].hex() == coinbase["hash"]
        assert len(coinbase["vin"]) == 1 and raw[4:7] == bytes.fromhex("000101")
        assert raw[-38:-4] == bytes.fromhex("0120") + bytes(32)
        assert coinbase["vout"][-1]["scriptPubKey"]["hex"] == template["default_witness_commitment"]
        assert coinbase["vout"][0]["scriptPubKey"]["hex"] == node.rpc("validateaddress", pool_address)["scriptPubKey"]
        assert coinbase["vout"][0]["value"] * 100_000_000 == template["coinbasevalue"]
        assert node.rpc("gettransaction", coinbase["txid"])["confirmations"] == 1
        wait_for(lambda: peer.rpc("getbestblockhash") == block["hash"])
        payout = check_payouts(args.postgres_database, pool["id"], node, peer, funding, miner, stratum, block) if args.postgres_database else {}
        print(json.dumps(dict(node=node.rpc("getnetworkinfo")["subversion"], height=block["height"],
                              block=block["hash"], coinbase=coinbase["txid"], witness_spend=txid,
                              address_type=args.address_type, ordinary_share=True, peer_accepted=True, **payout)), flush=True)
    except Exception:
        log = directory / "pool.log"
        if log.exists():
            print("\n".join(log.read_text(errors="replace").replace(password, "[redacted]").splitlines()[-25:]))
        raise
    finally:
        for process in reversed(processes):
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    if not __debug__:
        parser.error("Run Python with assertions enabled to verify the build.")
    parser.add_argument("--bgoldd", required=True, type=Path)
    parser.add_argument("--pool", required=True, type=Path)
    parser.add_argument("--example", type=Path, help="BTG pool configuration template (defaults to the repository example)")
    parser.add_argument("--address-type", choices=["legacy", "p2sh-segwit", "bech32", "bech32m"], default="p2sh-segwit")
    parser.add_argument("--postgres-database", help="Disposable local database with createdb.sql and an installed, resumed wallet payout control. Set PGPASSWORD for its miningcore role.")
    args = parser.parse_args()
    if args.example is None:
        args.example = Path(__file__).resolve().parent / "../../examples/bitcoin_gold_pool.json"
    if not args.example.is_file():
        parser.error("Cannot find the Bitcoin Gold pool template. Supply --example /path/to/bitcoin_gold_pool.json.")
    args.pool = args.pool.resolve(strict=True)
    args.bgoldd = args.bgoldd.resolve(strict=True)
    replay_mainnet(args.pool.parent)
    with tempfile.TemporaryDirectory(prefix="miningcore-btg-") as temporary:
        exercise(args, Path(temporary))
