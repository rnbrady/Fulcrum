# Proof of Concept: Adding a `spent_by` index and field to Fulcrum

## Problem

`blockchain.transaction.get` with `verbose=true` proxies bitcoind's `getrawtransaction` verbatim. The `vout` array has no spending info. Clients must do expensive reverse lookups to determine if/how outputs were spent.

## Solution

An opt-in `spent_by` index that maps every spent TXO to the transaction (and vin) that spent it. When enabled, verbose `transaction.get` responses gain a `spent_by` object on each spent vout entry:

```json
{
  "n": 1,
  "scriptPubKey": { "..." },
  "value": 0.1360904,
  "spent_by": {
    "txid": "abcd...",
    "vin": 2
  }
}
```

Unspent outputs have no `spent_by` field.

## Configuration

Enable via config file:

```
spent_by_index = true
```

Default is off. Follows the RPA feature toggle pattern: config flag in `Options`, Storage gate via `isSpentByIndexEnabled()`, Controller enables mempool tracking at startup.

## Implementation

### 1. Config toggle

**Files:** `Options.h`, `Options.cpp`, `App.cpp`

- `Options::SpentByIndex` struct with `enabled = false` default
- Parsed from config via `conf.boolValue("spent_by_index", ...)`
- Logged at startup

### 2. RocksDB column family: `"spent_by"`

**Files:** `Storage.cpp`

- New CF handle in `RocksDBHandlesEtc`, registered via `colFamsTable`
- Point-lookup optimized (`OptimizeForPointLookup`)
- **Key:** TXO bytes (35B wide format: 32B txhash + 3B IONum)
- **Value:** CompactTXO bytes (9B wide format, little-endian: 6B txNum + 3B IONum)

The value encodes the spending tx's txNum and the vin index. The txNum is resolved to a txHash at query time via the existing LRU-cached `hashForTxNum` lookup.

### 3. Block processing population

**Files:** `Storage.cpp` (`addBlock`, ~line 3797)

During `addBlock()`, for each non-coinbase input:
- Standard spends (UTXO from prior block): writes `{spentTXO} -> {spendingTxNum, vinIdx}` to the `spent_by` CF
- Same-block spends (`spentInInputIndex` set): same write, using the in-block txNum

All writes are part of the existing `WriteBatch`, so they're atomic with the block commit. Gated on `isSpentByIndexEnabled()`.

Uses `ppb->numForInputIdx(inum)` to convert the global input index to a per-tx vin index.

### 4. UndoInfo for reorg support

**Files:** `Storage.cpp`

- Added `spentByKeys` vector to the `UndoInfo` struct
- Bumped serialization to v4 (`UndoInfoSerHeader`), appending spentByKeys after the existing delUndos section
- Backward compatible: v1-v3 undo entries deserialize with empty `spentByKeys`
- `undoLatestBlock` batch-deletes all `spent_by` entries using the saved keys

### 5. Mempool reverse spending index

**Files:** `Mempool.h`, `Mempool.cpp`, `Controller.cpp`

- `spentByMap`: `unordered_map<TXO, pair<TxHash, IONum>>` on the `Mempool` struct
- Populated in `addNewTxs` for both confirmed and unconfirmed spends
- Cleaned in `dropTxs` (including descendants) and `confirmedInBlock`
- Gated by `spentByEnabled` flag, set by Controller at startup when feature is on (avoids wasting memory when off)

### 6. Storage query method

**Files:** `Storage.h`, `Storage.cpp`

```cpp
struct SpentByInfo { TxHash spendingTxHash; IONum vinIndex; };
std::optional<SpentByInfo> getSpentBy(const TXO &txo) const;
```

- Checks mempool `spentByMap` first (shared lock)
- Falls back to `spent_by` DB via `GenericDBGet`
- Resolves CompactTXO's txNum to txHash via `hashForTxNum`
- Returns `nullopt` if unspent or feature disabled

### 7. RPC handler augmentation

**Files:** `Servers.cpp` (`rpc_blockchain_transaction_get`, ~line 2276)

Custom `BitcoinDSuccessFunc` lambda replaces the default pass-through:
1. Short-circuits if not verbose or feature disabled
2. Iterates vout array, constructs TXO for each entry
3. Calls `getSpentBy()`, adds `"spent_by": {"txid": "...", "vin": N}` if spent
4. Returns the augmented response

### 8. DB feature flag

**Files:** `Storage.cpp`

Meta flag integration so existing DBs without the index degrade gracefully (queries return `nullopt` rather than erroring).

## Correctness

### Chain reorgs

Handled atomically via `undoLatestBlock`: the saved `spentByKeys` in the undo entry are batch-deleted in the same `WriteBatch` as the rest of the undo.

### Mempool evictions (`dropTxs`)

Descendants are expanded before cleanup. Both `confirmedSpends` and `unconfirmedSpends` entries are removed from `spentByMap`.

### `confirmedInBlock`

Mempool entries for confirmed txs are removed from `spentByMap` as those spends transition to the on-disk index.

## Performance

- **DB size math:** each `spent_by` row stores a 35-byte TXO key + 9-byte CompactTXO value = **44 bytes/spent output** before LSM metadata effects.
- **Measured sample density:** on a local test DB, `spent_by` had `1,767,954` entries using `75,199,621` SST bytes, or **42.53 bytes/entry**.
- **Sizing table (GiB):**

| Spent outputs | 44 B schema math | 42.53 B measured density |
|---|---:|---:|
| 500M | 20.5 | 19.8 |
| 600M | 24.6 | 23.8 |
| 700M | 28.7 | 27.7 |
| 800M | 32.8 | 31.7 |
| 900M | 36.9 | 35.6 |

- **Planning headroom:** because RocksDB compaction/WAL can temporarily inflate space usage, provision additional free disk beyond steady-state estimates.
- **Write overhead:** One additional key-value pair per input in the existing `WriteBatch` during block processing.
- **Query overhead:** One DB read per vout in verbose `transaction.get` (typically 2-5 reads per tx).
- **Mempool overhead:** One hash map entry per spent output in mempool.

## Limitations

- **Backfill can take time on existing DBs.** If enabled after initial sync, Fulcrum now backfills historical `spent_by` data from the last synced height to tip in the background. Full resync is not required, but the one-time backfill pass may take a while depending on chain height and hardware.

## Files changed

| File | Changes |
|------|---------|
| `src/Options.h` | `SpentByIndex` config struct |
| `src/Options.cpp` | Serialization to options map |
| `src/App.cpp` | Config file parsing |
| `src/Storage.h` | `SpentByInfo` struct, `getSpentBy()`, `isSpentByIndexEnabled()` |
| `src/Storage.cpp` | CF registration, block processing writes, undo ser/deser v4, query method, DB flag |
| `src/Mempool.h` | `spentByMap`, `spentByEnabled` |
| `src/Mempool.cpp` | Populate/cleanup of `spentByMap` |
| `src/Controller.cpp` | Enable mempool tracking at startup |
| `src/Servers.cpp` | RPC handler augmentation |

## Testing (chipnet, ~295k blocks)

| Test | Result |
|------|--------|
| Spent output | `spent_by` object present with correct `txid` and `vin` |
| Cross-verification | Spending tx's vin correctly references the original TXO |
| Multi-output tx | All outputs correctly show their spender with correct vin indices |
| Unspent output | No `spent_by` field |
| Feature disabled | No `spent_by` field in responses |
| Existing DB reuse | Restarting without the flag works with no errors |
