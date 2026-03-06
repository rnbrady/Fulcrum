# Add `spent_by` fields to transaction.get verbose responses

## Problem

`transaction.get` with `verbose=true` proxies bitcoind's `getrawtransaction` verbatim. The `vout` array has no spending info. Clients must do their own expensive reverse lookups to determine if/how outputs were spent.

## Desired output

Each vout entry gains optional fields:
```json
{
  "n": 1,
  "scriptPubKey": { ... },
  "value": 0.1360904,
  "spent_by_txid": "abcd...",
  "spent_by_vin": 2
}
```
If unspent, these fields are absent.

## Architecture

### 1. New RocksDB column family: "spent_by"

**Files:** `src/Storage.h`, `src/Storage.cpp`

Lighter approach (recommended): Store CompactTXO (txNum, 8-9 bytes) + IONum of the vin (2-3 bytes). Resolve txhash from txNum at query time via the existing fast `txnum2txhash` lookup.

- **Key:** TXO (prevoutHash + outN, 34-35 bytes) — the output that was spent
- **Value:** CompactTXO of spending tx (8-9 bytes) + IONum of vin (2-3 bytes) = ~11 bytes

### 2. Populate during block processing

**Files:** `src/Storage.cpp` (addBlock, ~line 3751-3796), `src/BlockProc.cpp`

During `addBlock()`, when processing inputs (the "add spends" section ~line 3751):
1. For each non-coinbase input that spends a UTXO: Write to `spent_by` DB: `{prevoutHash:prevoutN} -> {spending_txNum, vin_index}`
2. For same-block spends (where `spentInInputIndex` is set): Also write the spent_by entry since we have all the info.
3. In undo info: Track these entries so they can be removed during reorg (`undoLatestBlock`).

### 3. Mempool spending tracking

**Files:** `src/Mempool.h`, `src/Mempool.cpp`

The mempool already tracks `confirmedSpends` and `unconfirmedSpends` per-tx. For a query, we need a reverse lookup: given TXO, find the mempool tx that spends it.

Add a reverse index to the Mempool struct:
```cpp
std::unordered_map<TXO, std::pair<TxHash, IONum>> spentByMap;
```
Populated when txs are added to mempool, cleared when removed.

### 4. Storage query method

**Files:** `src/Storage.h`, `src/Storage.cpp`

Add method:
```cpp
struct SpentByInfo { TxHash spendingTxHash; IONum vinIndex; bool inMempool; };
std::optional<SpentByInfo> getSpentBy(const TXO &txo) const;
```

Logic:
1. Check mempool reverse index first (for most recent spending)
2. Check `spent_by` DB
3. Return nullopt if unspent

### 5. Modify transaction.get RPC handler

**Files:** `src/Servers.cpp:2262-2288`

Currently uses `BitcoinDSuccessFunc()` which echoes bitcoind's response verbatim. Change to a custom success function that:
1. Receives the bitcoind verbose response (QVariantMap)
2. Only augments if `verbose=true`
3. For each entry in `vout` array: query `Storage::getSpentBy(txid, n)`
4. If spent, add `"spent_by_txid"` and `"spent_by_vin"` fields
5. Return the augmented response

Typical transactions have 2-5 outputs, so the per-vout lookup overhead is small.

### 6. Database migration / rebuild requirement

Since this is a new column family, existing databases won't have spending data. Options:
- **Option A (recommended):** Add a `spent_by` DB version flag. If missing/old, the spent_by fields simply won't appear in responses until a full resync. Document this.
- **Option B:** Force a full resync on upgrade. Disruptive.
- **Option C:** Background rebuild — scan existing blocks to populate. Slower but non-disruptive.

## Performance considerations

- DB size increase: ~11 bytes per spent output. For ~800M spent outputs (BCH mainnet), ~8.8 GB additional.
- Write overhead: One additional DB write per input processed during block sync.
- Query overhead: One DB read per vout in transaction.get verbose response (typically 2-5 reads).
- Mempool overhead: Additional hash map in memory, proportional to mempool size.

## Testing plan

- Sync a few blocks and verify spent_by DB is populated
- Query transaction.get verbose for a tx with spent outputs — verify spent_by_txid and spent_by_vin fields present
- Query for a tx with unspent outputs — verify no spent_by fields
- Query for a tx with outputs spent in mempool — verify mempool spending info
- Test reorg: verify spent_by entries are properly undone
- Test resync from scratch to verify full DB population

## Key code references

- Current transaction.get handler: `src/Servers.cpp:2262-2288` — uses `generic_async_to_bitcoind` with default `BitcoinDSuccessFunc()`
- Block processing / add spends: `src/Storage.cpp` addBlock ~line 3751-3796
- Existing column families / DB setup: `src/Storage.cpp` (search for column family creation)
- Mempool tx tracking: `src/Mempool.h` — `confirmedSpends`, `unconfirmedSpends` per-tx
- CompactTXO / TXO types: `src/TXO.h`
- Undo mechanism: `src/Storage.cpp` undoLatestBlock
