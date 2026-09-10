# Spent_by Compact Outpoint -> Compact Inpoint: Requirements Brief

Date: 2026-03-07
Audience: Future implementation session
Status: Draft requirements baseline

## 1) Goal

Define the requirements for evolving the `spent_by` index from:

- Current logical model: `TXO(txid,vout) -> (spending txid, vin)`
- New storage model target: `compact outpoint -> compact inpoint`

Where:

- `compact outpoint` means `(prevoutTxNum, prevoutN)` in compact form.
- `compact inpoint` means `(spendingTxNum, vinIdx)` in compact form.

The goal is to materially reduce disk usage while preserving current user-facing behavior.

## 2) Scope

In scope:

- Confirmed-chain `spent_by` index storage model.
- Backfill and forward-sync parity requirements.
- Reorg/undo correctness requirements.
- RPC behavior requirements for `blockchain.transaction.get` with `verbose=true`.
- Performance and capacity targets for the new model.

Out of scope:

- New public RPC methods.
- Changes to Electrum protocol semantics.
- Changes to mempool policy semantics beyond compatibility with the new storage model.

## 3) Baseline and Motivation

- Current spent_by row payload is approximately `35B key + 9B value = 44B` per spent output before LSM overhead.
- Prior measured density was approximately `42.53 B/entry` on sample data.
- Compact-to-compact target payload is approximately `9B + 9B = 18B` per spent output.
- Expected steady-state size reduction factor is approximately `18/44 = 0.409` (about 59% smaller).

Capacity planning target from this model:

- 500M spent outputs: about 8.1 GiB at measured-density scaling.
- 700M spent outputs: about 11.3 GiB at measured-density scaling.
- 900M spent outputs: about 14.6 GiB at measured-density scaling.

## 4) Functional Requirements

FR-1: Semantic mapping

- The index must represent exactly: "this confirmed outpoint was spent by this confirmed inpoint."
- For each spent confirmed outpoint, there is at most one canonical spender.

FR-2: Query behavior stability

- User-visible RPC behavior must remain unchanged.
- `blockchain.transaction.get` (`verbose=true`) must continue to expose `spent_by: {txid, vin}` for spent vouts.
- Unspent outputs must continue to omit `spent_by`.

FR-3: Feature gating

- Existing `spent_by_index` config flag remains authoritative.
- When disabled, no on-disk spent_by indexing work is required and no `spent_by` fields are added to RPC responses.

FR-4: Forward sync coverage

- All eligible non-coinbase spends in new blocks must be indexed.
- Same-block spends must be indexed correctly.

FR-5: Backfill coverage

- Historical backfill must produce the same logical index state as if the node had indexed from genesis.
- Backfill must be resumable and monotonic by height.

FR-6: Isomorphism requirement

- Forward-sync and backfill must be isomorphic in outcome.
- Reorg behavior must be equivalent regardless of whether entries were created by forward sync or backfill.

FR-7: Reorg safety

- Undo processing must reliably remove spent_by entries introduced by disconnected blocks.
- No stale spent_by mappings may remain after rollback.

FR-8: Chain consistency during backfill

- Backfill must only commit data for blocks that match the current canonical chain at that height.
- Any detected hash mismatch must fail fast and avoid committing inconsistent data.

FR-9: Determinism and idempotency

- Re-running backfill for already-completed heights must not produce divergent results.
- Partial progress after interruption must be recoverable without manual surgery.

FR-10: Mempool compatibility

- Mempool `spent_by` behavior remains functionally compatible with confirmed index behavior.
- Confirmed index and mempool view must converge correctly when transactions confirm or are evicted.

## 5) Non-Functional Requirements

NFR-1: Disk usage

- New steady-state spent_by footprint should target approximately 40% of the current format at equal chain state.
- Documentation and release notes must publish updated sizing guidance in GiB for multiple chain-size scenarios.

NFR-2: Backfill performance

- Backfill must remain operationally practical for existing production datasets.
- Any throughput regression vs current spent_by backfill must be measured and documented.

NFR-3: Read performance

- `verbose` transaction queries with spent_by enabled must remain within acceptable latency for typical workloads.
- Any read amplification introduced by compact-key resolution must be benchmarked and reported.

NFR-4: Write-path stability

- Block connect/disconnect throughput must remain stable enough for normal sync and reorg handling.
- No correctness tradeoff is allowed to meet throughput targets.

NFR-5: Atomicity

- Per-block writes to spent_by and related progress markers must remain atomic.
- No state may be committed where sync-progress claims advance without corresponding index writes.

NFR-6: Resource bounds

- Additional RAM overhead beyond current feature behavior should be minimized and measured.
- Temporary disk amplification from compaction/WAL must be reflected in operator guidance.

## 6) Data and Compatibility Requirements

CR-1: Backward compatibility policy

- Backward compatibility with prior spent_by on-disk encoding is not required for this change.
- The migration policy must still be explicit and safe for operators.

CR-2: Upgrade path clarity

- Operators must have a clear required action if they already have spent_by data in the prior encoding.
- Startup behavior must avoid silently mixing incompatible encodings.

CR-3: Metadata integrity

- Any index versioning or mode markers used to identify encoding must be unambiguous.
- Mismatch between configured mode and stored mode must produce deterministic behavior.

## 7) Observability and Operability Requirements

OR-1: Progress visibility

- Backfill progress reporting must remain clear (synced height, tip height, rates, ETA where feasible).

OR-2: Failure visibility

- Chain mismatch, decode mismatch, or integrity failures must emit actionable logs.
- Errors must identify height and relevant identifiers needed for diagnosis.

OR-3: Capacity communication

- Docs must include updated per-entry math and projected GiB table.
- Docs must explicitly state that additional free-space headroom is required for compaction/WAL.

## 8) Verification Requirements

VR-1: Correctness tests

- Spent output resolves to correct `txid` and `vin`.
- Unspent output has no `spent_by`.
- Same-block spend is represented correctly.
- Reorg removes spent_by entries for disconnected blocks.
- Backfill-created entries roll back identically to forward-created entries.

VR-2: Consistency tests

- Backfill against changing tip must reject non-canonical block data at the indexed height.
- Restart/resume must not duplicate or corrupt progress.

VR-3: Performance tests

- Measure and report: backfill throughput, sync throughput impact, RPC lookup latency impact.
- Measure and report final spent_by table size on representative dataset(s).

VR-4: Regression tests

- Existing behavior with `spent_by_index=false` must remain unchanged.
- Existing RPA behavior must remain unaffected.

## 9) Acceptance Criteria

The change is acceptable when all conditions are met:

- All functional requirements FR-1 through FR-10 are satisfied.
- Disk footprint improvements are demonstrated and documented with measured data.
- Reorg and backfill isomorphism is demonstrated by tests.
- Operational docs are updated with new sizing math and operator guidance.
- No critical correctness regressions are introduced in sync, reorg, or RPC behavior.

## 10) Open Questions for Next Session

- What maximum read-latency regression, if any, is acceptable for verbose transaction lookups?
- What operator migration behavior is preferred for prior spent_by encoding: automatic rebuild trigger or explicit startup failure with instruction?
- What benchmark dataset(s) will be treated as release-signoff references?

