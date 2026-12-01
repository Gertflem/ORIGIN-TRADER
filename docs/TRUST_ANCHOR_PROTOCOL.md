# ORIGIN TRADER — Trust-Anchor Protocol

**Status:** Proposed normative design specification. Not design-approved. Not implementation-approved. Not implemented.
**Baseline:** No formal design-approved baseline has been established.
**Normative terms:** MUST, MUST NOT, SHOULD, MAY.

---

## 1. Scope, authority and relationships

### 1.1 Authority hierarchy

| Document | Role |
|---|---|
| `CONSTITUTION.md` §9.1 | Universal ORIGIN Security Standard. Highest authority. |
| `TECHNICAL_SPEC.md` §12 | Authoritative ORIGIN TRADER security architecture. |
| `docs/TRUST_ANCHOR_PROTOCOL.md` (this document) | Detailed normative product protocol for backup trust anchors. |

This protocol MUST be read together with `TECHNICAL_SPEC.md` §12. Where this document is more specific, it governs the backup trust-anchor mechanism; the Constitution and §12 govern all other security requirements. This protocol MUST NOT weaken any requirement in `CONSTITUTION.md` or `TECHNICAL_SPEC.md` §12.

### 1.2 Scope

This protocol specifies the generation, signing, commitment, journal persistence, offline retention, verification and recovery of ORIGIN TRADER backup checkpoints. It defines how a backup manifest and artifact are bound to a database identity and to a trusted checkpoint chain, and how local rollback is detected against an independently retained offline anchor.

The initial trust state MUST be `UNENROLLED`. Key availability, a public key, journal, backup or self-consistent chain MUST NOT imply trust. Key generation, key enrollment and trust genesis each require separate explicit human authorization. Recovery MUST NOT establish initial trust. Enrollment establishes trust identity only; it MUST NOT establish continuity with a previously trusted state. Trust identity, trust continuity, runtime operating mode and execution authority are distinct. No Trust Anchor state or approval grants execution authority. `event_binding` MUST remain `UNBOUND` until a separate event-evidence architecture is designed, approved, implemented and independently verified.

### 1.3 Out of scope

This protocol does not specify event capture, market data validation, trading execution, or the internal design of the ORIGIN protected authority beyond the signing-authority interface described here.

This protocol MUST NOT authorize order execution or any change from the accepted OBSERVE-only architecture.

### 1.4 Current implementation status

The mechanism described here is **not implemented**. No signed checkpoint, trusted-state journal, CNG signing key or offline anchor exists in the current product. This document is a specification, not an operational claim.

### 1.5 Future design-approval record

This template records no approval. It MUST be completed only by a separate, explicit design-approval decision against an exact document baseline. Design approval MUST NOT be interpreted as implementation approval or operational trust activation.

| Field | Decision record |
|---|---|
| Decision ID | |
| Approver | |
| Approval date (UTC) | |
| Exact document baseline (commit or file SHA-256) | |
| Repository HEAD and working-tree state | |
| Approved scope | |
| Decision scope | Design approval only |
| Implementation remains unauthorized | YES |
| Operational trust activation remains unauthorized | YES |

Implementation approval requires a separate decision after all applicable acceptance gates pass. Operational trust activation requires its own separate authorization.

---

## 2. Definitions and identities

### 2.1 Terms

| Term | Definition |
|---|---|
| Backup | A finalized copy of a database file together with its completion manifest |
| Manifest | The signed-then-untrusted metadata record describing a backup; see §4.1 |
| Checkpoint | A canonical record binding a manifest digest, database identity, sequences and the previous checkpoint digest; see §4.2 |
| Trusted head | The latest checkpoint durably committed in the protected local trust-state store |
| Offline anchor | The latest operator-approved checkpoint retained on offline media |
| Trusted-state authority | The component that owns the protected local journal, counters and trusted head |
| Signer | The restricted component that holds the CNG private key and signs exact checkpoint payloads |
| Coordinator | The component that creates backups and requests checkpoint transitions |
| Inventory verifier | The read-only component that verifies backups against the trusted head |
| Human recovery authorizer | A registered human authorized to approve one exact recovery scope through a conforming independent approval method |
| Approval authority | The independently verifiable identity/authorization and one-time acceptance mechanism used for human approvals |

### 2.2 Identities

Each identity is a 16-byte UUID. Identities are distinct and MUST NOT be treated as interchangeable.

| Identity | Scope | Created | Stored |
|---|---|---|---|
| `installation_id` | One ORIGIN installation | First install | Protected state store |
| `database_id` | One database object | Database initialization | `database_metadata` table inside the database; protected state |
| `event_stream_id` | One event stream | Database initialization | `database_metadata` table; checkpoint |
| `backup_id` | One backup attempt | Backup creation | Manifest; checkpoint |
| `migration_attempt_id` | One migration attempt | Migration | Manifest |

A database UUID alone MUST NOT be treated as proof of authenticity. It becomes meaningful only when bound to the trusted checkpoint chain and, for cross-installation detection, to the offline anchor.

---

## 3. Sequence and counter model

### 3.1 Sequences

| Sequence | Purpose | Advances when | Reuse |
|---|---|---|---|
| `attempt_sequence` | Reservation / attempt identity; audit | Every reserve request | NEVER |
| `checkpoint_sequence` | Backup chain position allocated to a transition | Every reserve request | NEVER; an aborted allocation leaves a permanent gap |
| `event_sequence` | Logical event order | An event is committed | Never |
| `event_chain_head` | Logical event hash-chain head | An event is committed | Never |

`event_sequence` and `attempt_sequence` MUST NOT be treated as interchangeable. `checkpoint_sequence` is assigned by the trusted-state authority at allocation time as `last_allocated_checkpoint_sequence + 1`, regardless of whether the transition later commits or aborts.

### 3.2 Allocation rules

1. A reservation consumes an `attempt_sequence`, including failed or interrupted attempts.
2. A transition consumes the next `checkpoint_sequence` at allocation, whether it later commits or aborts. The allocation becomes durable only when a `SEQUENCE_ALLOCATION` journal record carrying the sequence is flushed (§8.2). A torn or uncertain `SEQUENCE_ALLOCATION` MUST NOT be discarded or treated as unused; recovery MUST fail closed until the allocation state is resolved.
3. An aborted or abandoned transition MUST append an `ABORTED_TRANSITION` or `ABANDONED_ALLOCATION` journal record carrying the consumed `checkpoint_sequence`. The resulting gap is valid history and MUST NOT be reused.
4. The verifier MUST NOT require `checkpoint_sequence` contiguity. It MUST require `candidate.checkpoint_sequence > trusted_head.checkpoint_sequence` and digest-chain continuity.
5. One active trust-state transition MUST exist per database. Competing transition requests MUST be rejected while a pending transition exists.
6. The trusted-state authority MUST serialize transitions with a durable operation lock as defined in §6.4.

### 3.3 Sequence allocation decision

Two approaches were assessed:

| Approach | Crash recovery | Duplicates / replay | Fork detection | Audit clarity | Complexity |
|---|---|---|---|---|---|
| A. Reuse the uncommitted sequence after abort | Requires an unambiguous operation identity and a rule to select among pending records; two pending records may share one sequence | Ambiguous without a unique binding to the expected operation | Unchanged | Gaps hidden | Higher |
| B. Consume the sequence permanently on abort | Unique binding: each sequence belongs to exactly one operation; no reuse | No ambiguity | Unchanged | Gaps explicit | Lower |

**Decision: Approach B.** Every allocated `checkpoint_sequence` is consumed permanently, whether the transition commits or aborts. An aborted transition appends an `ABORTED_TRANSITION` record and leaves a permanent gap. The verifier requires strict sequence increase and digest-chain continuity, not contiguity. This removes the possibility of two pending records sharing one sequence and avoids relying on "greatest sequence" selection, which is not safe without a proven unique binding.

---

## 4. Object formats

All integer counters and sequence numbers in JSON objects MUST be decimal strings matching `^[0-9]{1,20}$` with no leading zeros except `"0"`, and MUST be within `0 .. 2^64-1`. JSON numbers MUST NOT be used for these fields.

### 4.1 Backup manifest

| Field | Type | Notes |
|---|---|---|
| `manifest_format_version` | decimal string | `"1"` |
| `status` | string | `INCOMPLETE`, `VERIFIED`, `REJECTED` |
| `backup_id` | UUID string | |
| `migration_attempt_id` | UUID string | equals `backup_id` for migration backups |
| `database_id` | UUID string | |
| `event_stream_id` | UUID string | |
| `installation_id` | UUID string | |
| `generation` | decimal string | reservation attempt counter |
| `source_path` | absolute path string | not a security identity |
| `source_schema_version` | decimal string | |
| `snapshot_utc`, `verification_utc` | UTC string | |
| `event_count`, `highest_event_id`, `sqlite_sequence` | decimal string or null | |
| `journal_mode`, `synchronous` | string | |
| `sha256` | 64-char lowercase hex | artifact content digest |
| `checksum_scope` | string | |

Duplicate keys MUST be rejected. Malformed input MUST be rejected.

### 4.2 Checkpoint

| Field | Type | Notes |
|---|---|---|
| `signature_domain` | string | `ORIGIN-TRADER-BACKUP-CHECKPOINT-v1` |
| `checkpoint_format_version` | decimal string | `"1"` |
| `key_id` | 64-char lowercase hex | `SHA-256(public_key_blob)` |
| `key_version` | decimal string | |
| `signature_algorithm` | string | `ECDSA_P256_SHA256` |
| `signature_encoding` | string | see §5.5 |
| `installation_id` | UUID string | |
| `database_id` | UUID string | |
| `event_stream_id` | UUID string | |
| `backup_id` | UUID string | |
| `migration_attempt_id` | UUID string | |
| `attempt_sequence` | decimal string | reservation counter |
| `checkpoint_sequence` | decimal string | committed chain position |
| `previous_checkpoint_digest` | 64-char lowercase hex | |
| `manifest_format_version` | decimal string | |
| `manifest_canonical_sha256` | 64-char lowercase hex | SHA-256 of the canonical manifest bytes defined in §5.2.1 |
| `source_schema_version` | decimal string | |
| `event_count`, `highest_event_id`, `sqlite_sequence` | decimal string or null | |
| `checkpoint_time` | UTC string | |
| `epoch_id` | UUID string | sequence namespace; a UUID assigned once at trust establishment for the initial epoch and never reused |
| `event_binding` | string | `UNBOUND` until §11 applies |
| `rotation` | object or null | see §7.3; null for a normal checkpoint |

The `signature` field MUST NOT be part of the signed bytes.

### 4.3 Public-key identity record

`key_id`, `key_version`, `signature_algorithm`, `signature_encoding`, `public_key_blob_type` (`BCRYPT_ECCPUBLIC_BLOB`), `public_key_blob` (Base64 CNG ECC public key blob), `provider_name`, `created_utc`, `status` (`ACTIVE`, `RETIRED`, `REVOKED`), `installation_id`.

### 4.4 Trusted latest-checkpoint record

`installation_id`, `database_id`, `event_stream_id`, `checkpoint_sequence`, `checkpoint_digest`, `checkpoint_time`, `key_id`, the full canonical checkpoint, `signature`, `updated_utc`.

### 4.5 Pending operation record

`operation_id`, `database_id`, `backup_id`, `attempt_sequence`, `checkpoint_sequence`, `phase`, `manifest_canonical_sha256`, `previous_checkpoint_digest`, `checkpoint_time`, `key_id`, `authorization_digest`, `transition_authorization_nonce`, `created_utc`, `updated_utc`.

### 4.6 Offline anchor record

Canonical JSON (§5.2) with decimal-string counters and the following fields:

| Field | Type | Notes |
|---|---|---|
| `record_type` | string | `OFFLINE_ANCHOR` |
| `anchor_format_version` | decimal string | `"1"` |
| `checkpoint_head_digest` | 64-char lowercase hex | |
| `checkpoint_sequence` | decimal string | |
| `database_id` | UUID string | |
| `installation_id` | UUID string | |
| `key_id` | 64-char lowercase hex | |
| `previous_anchor_digest` | 64-char lowercase hex | |
| `committed_utc` | UTC string | |
| `anchor_checksum` | 64-char lowercase hex | SHA-256 of the canonical JSON excluding `anchor_checksum` |

### 4.7 Offline approval record

Canonical JSON (§5.2) with decimal-string counters and the following fields:

| Field | Type | Notes |
|---|---|---|
| `record_type` | string | `OFFLINE_APPROVAL` |
| `approval_format_version` | decimal string | `"1"` |
| `approval_id` | UUID string | |
| `approval_nonce` | hex string | |
| `checkpoint_head_digest` | 64-char lowercase hex | |
| `checkpoint_sequence` | decimal string | |
| `database_id` | UUID string | |
| `installation_id` | UUID string | |
| `key_id` | 64-char lowercase hex | |
| `previous_anchor_digest` | 64-char lowercase hex | |
| `approver_id` | UTF-8 string | Registered human identity; not proof by itself |
| `authorization_registry_id` | UTF-8 string | |
| `authorization_registry_version` | UTF-8 string | |
| `authentication_method_id` | UTF-8 string | |
| `authentication_evidence` | method-specific strict object | Must authenticate the exact canonical approval contents |
| `authority_id` | UTF-8 string | Independent one-time approval authority |
| `authority_receipt_id` | UTF-8 string | Unique idempotent acceptance receipt |
| `authority_receipt` | method-specific strict object | Binds this approval and consumed nonce to the exact anchor scope |
| `authority_receipt_digest` | 64-char lowercase hex | Integrity reference only; receipt authentication is independently verified |
| `approved_utc` | UTC string | |
| `expires_utc` | UTC string | |
| `approval_digest` | 64-char lowercase hex | Digest of the canonical approval core defined in §4.9.11; reference only |
| `approval_checksum` | 64-char lowercase hex | SHA-256 of the canonical JSON excluding `approval_checksum` |

`approval_digest` is SHA-256 of the canonical JSON containing the approval identity, nonce, proposal bindings, approver, registry, authentication-method identifier, approval time and expiry, excluding `authentication_evidence`, authority-receipt fields, `approval_digest` and `approval_checksum`. The human-authentication evidence and independently verifiable authority receipt MUST both bind this exact digest and the complete anchor scope. The receipt MUST attest that the bound nonce was consumed before expiry. The `approval_checksum` is an integrity check only and MUST NOT be described as authentication. This record concerns offline-anchor approval only and MUST NOT be used as proof of human recovery approval.

### 4.8 Strict schema validation

Every protocol object MUST be validated against a strict schema before it is canonicalized, hashed or authenticated. Canonicalization and structural validation MUST agree on exactly which object is authenticated or hashed.

- **Unknown fields:** rejected. No extensibility mechanism is defined; a field not listed for the object is invalid.
- **Missing required fields:** rejected.
- **Duplicate JSON object keys:** rejected. Parsing MUST use a duplicate-detecting parser.
- **Invalid types:** rejected (for example a decimal-string counter supplied as a JSON number).
- **Invalid enum values:** rejected (`status`, `record_type`, `phase`, `provider_name`, key `status`, and all other enumerated fields).
- **Numeric representation:** every counter, sequence, generation and version field MUST be a decimal string matching `^[0-9]{1,20}$` within `0 .. 2^64-1`. JSON numbers MUST NOT be used.
- **Null and optional fields:** null is permitted only where the schema explicitly allows it. Required fields MUST NOT be null.
- **Version compatibility:** `manifest_format_version`, `checkpoint_format_version`, `anchor_format_version`, `approval_format_version`, `trust_store_generation` and `recovery_epoch_level` MUST equal the supported value/range; unsupported versions are rejected.
- **Rotation fields:** `rotation` is null or an object with exactly the fields defined in §7.3 for its `phase`; unknown rotation fields are rejected.
- **Journal records:** the envelope and each payload MUST contain exactly the fields of §4.9.2–§4.9.18 and §4.9.20. `RECOVERY_APPROVAL` (§4.9.19) and its authority receipt (§4.9.21) are external authenticated objects, not journal records. The `record_type` enum is defined in §8.1; unknown, missing or extra fields are rejected.
- **Recovery epoch level:** `recovery_epoch_level` MUST be a decimal string in `1..3`; this protocol defines no reset.
- **Quarantine identity:** `quarantine_id` MUST equal the lowercase-hex SHA-256 of the canonical §4.9.12 quarantine-evidence object excluding `evidence_checksum`.
- **Reservation identity:** `reservation_id` and `reserved_epoch_id` MUST be UUIDv4 and MUST be unique per installation; a `reserved_epoch_id` MUST NOT be reused after it has been recorded, even if the reservation is torn (§8.6.5).
- **Custody register:** the genesis, entry and transition schemas are §4.9.14–§4.9.16; `register_id` MUST be distinct from `medium_id`; the register and the independent physical custody reference are outside the application's writable state.
- **Trust-store records:** strict field-level schemas are defined in §4.9.1; unknown fields are rejected.
- **Self-exclusion:** `record_checksum`, `evidence_checksum`, `anchor_checksum`, `approval_checksum`, `generation_signature`, `recovery_signature` and `reservation_signature` cover the canonical object excluding only themselves. `approval_digest` is derived from the canonical recovery-approval core specified in §4.9.19; it is not itself an authenticator.

Every human authorization referenced by a digest or identity field MUST be independently authenticated and bound to the exact action and scope. The verifier MUST validate the approver's registered identity and authority, authentication evidence, freshness, expiry, revocation state, one-time nonce and independently verifiable acceptance evidence. A digest, checksum, identity string, Trust Anchor signature, write-protected medium or physical custody alone is not proof of human approval. Each action's strict approval-object schema and nonce scope MUST be defined before implementation.

An object that fails strict validation MUST NOT be canonicalized, hashed, signed or trusted.

### 4.9 Field-level schemas

All objects use canonical JSON (§5.2) with decimal-string counters, lowercase-hex digests, UUIDv4 strings for identities, and the types below. Unknown fields, missing required fields, duplicate JSON keys and invalid representations are rejected (§4.8). Every field that affects a security decision is covered by the canonical object that is hashed or signed. Unkeyed checksums (`record_checksum`, `evidence_checksum`, `anchor_checksum`, `approval_checksum`) are integrity only and MUST NOT be described as authentication.

The schemas in §4.9.1–§4.9.21 are versioned by the format-version fields they carry; an unsupported version MUST be rejected rather than interpreted.

#### 4.9.1 Trust-store generation record

Canonical JSON (§5.2). Every field MUST be present; no additional fields are permitted.

| Field | Type / encoding | Req. | Null | Range / length | Validation and canonical rules |
|---|---|---|---|---|---|
| `trust_store_generation` | decimal string | yes | no | `1 .. 2^64-1`, no leading zeros | Exactly one greater than the previous generation on the chain; genesis is `"1"`. |
| `previous_trust_store_digest` | 64-char lowercase hex | yes | genesis only | 64 chars | SHA-256 of the canonical previous generation record; `null` only when `trust_store_generation = "1"`. |
| `signing_key_id` | 64-char lowercase hex | yes | no | 64 chars | MUST identify an element of `enrolled_keys` whose `status` is `ACTIVE`; binds the generation signature to a key. |
| `enrolled_keys` | array of §4.3 key records | yes | no | 1..64 items | Each element validated as §4.3; `key_id` values MUST be unique within the array; at least one element MUST be `ACTIVE`. |
| `rotation_records` | array of §4.9.9 rotation objects | yes | no (empty allowed) | 0..64 items | `rotation_id` values MUST be unique within the array. |
| `revocation_state` | array of §4.9.10 revocation records | yes | no (empty allowed) | 0..64 items | Each element validated as §4.9.10; duplicate `key_id` entries rejected. |
| `medium_id` | UTF-8 string | yes | no | 1..256 chars | Identifies the authoritative write-once medium; MUST NOT equal `register_id`. |
| `generation_signature` | §5.5 signature encoding | yes | no | fixed by the signing key's `signature_encoding` | ECDSA P-256 over the canonical record excluding `generation_signature`; verified with the enrolled key identified by `signing_key_id`. |

#### 4.9.2 Journal envelope (all records)

| Field | Type / encoding | Req. | Null | Range / length | Validation and canonical rules |
|---|---|---|---|---|---|
| `record_type` | enum (§8.1) | yes | no | one of the §8.1 values | MUST be consistent with the `payload` schema for that type; the damaged `record_type` MUST NOT be used for recovery classification (§8.3). |
| `epoch_id` | UUID string | yes | no | UUID, 36 chars | Sequence-namespace identity; `RECOVERY_EPOCH` payload `epoch_id` MUST equal it. |
| `record_sequence` | decimal string | yes | no | `0 .. 2^64-1` | Monotonic and contiguous per `epoch_id`; starts at `"0"` for the first record of an epoch. |
| `operation_id` | UUID string | yes | no | UUID, 36 chars | Same value reused only for a retried identical operation (§8.5). |
| `attempt_sequence` | decimal string | yes | no | `>= 0` | Non-decreasing per `operation_id`. |
| `checkpoint_sequence` | decimal string | yes | no | `>= 0` | Epoch-scoped position; MUST NOT be compared across epochs (§8.6.4). |
| `previous_record_digest` | 64-char lowercase hex | yes | no | 64 chars | SHA-256 of the canonical previous record including its `record_checksum`; the first record of an epoch links to the last verified head of the predecessor state. |
| `payload` | object | yes | no | see §4.9.3–§4.9.18 and §4.9.20 | MUST validate against the schema for `record_type`; unknown or missing fields rejected. |
| `record_checksum` | 64-char lowercase hex | yes | no | 64 chars | SHA-256 of the canonical JSON object excluding `record_checksum` only. |

Framing: each record MUST be written as a `uint32_be` length prefix followed by exactly that many canonical JSON bytes (§8.1). A truncated frame fails checksum and is handled under §8.6, never silently discarded.

#### 4.9.3 `SEQUENCE_ALLOCATION` payload

| Field | Type / encoding | Req. | Null | Range / length | Validation and canonical rules |
|---|---|---|---|---|---|
| `allocated_sequence` | decimal string | yes | no | `>= 0` | MUST equal the envelope `checkpoint_sequence`; consumed permanently once durable (§8.3 rule 10). |
| `allocation_time` | UTC string | yes | no | ISO 8601 UTC | Record creation time; not a trust anchor. |

#### 4.9.4 `PENDING_TRANSITION` payload

| Field | Type / encoding | Req. | Null | Range / length | Validation and canonical rules |
|---|---|---|---|---|---|
| `manifest_canonical_sha256` | 64-char lowercase hex | yes | no | 64 chars | MUST equal the §5.2.1 manifest digest bound by the eventual checkpoint. |
| `checkpoint_canonical_sha256` | 64-char lowercase hex | yes | no | 64 chars | MUST equal the §5.2 digest of the checkpoint that will be committed. |
| `authorization_digest` | 64-char lowercase hex | yes | no | 64 chars | Reference to independently verifiable authorization for this exact transition; the digest alone is not authorization. |
| `transition_authorization_nonce` | lowercase hex string | yes | no | 32 chars (128 bits) | One-time nonce for the exact checkpoint signing authorization under Technical Specification §12.3; MUST be distinct from recovery-approval and offline-anchor approval nonces. |

#### 4.9.5 `COMMITTED_HEAD` payload

| Field | Type / encoding | Req. | Null | Range / length | Validation and canonical rules |
|---|---|---|---|---|---|
| `checkpoint_canonical_sha256` | 64-char lowercase hex | yes | no | 64 chars | MUST equal the pending record's value and the §5.2 digest of the stored checkpoint. |
| `signed_transition_record_digest` | 64-char lowercase hex | yes | no | 64 chars | SHA-256 of the canonical, durable §4.9.18 `SIGNED_TRANSITION` journal record, including its `record_checksum`; MUST resolve to the exact verified pending checkpoint. |
| `committed_utc` | UTC string | yes | no | ISO 8601 UTC | Commit time; not a trust anchor. |

#### 4.9.6 `ABORTED_TRANSITION` payload

| Field | Type / encoding | Req. | Null | Range / length | Validation and canonical rules |
|---|---|---|---|---|---|
| `reason` | enum (`OPERATOR_ABORT`, `RECOVERY`, `ERROR`) | yes | no | exact enum | `RECOVERY` is used only when the abort is part of a recovery procedure. |
| `aborted_utc` | UTC string | yes | no | ISO 8601 UTC | Abort time; not a trust anchor. |

#### 4.9.7 `ABANDONED_ALLOCATION` payload

| Field | Type / encoding | Req. | Null | Range / length | Validation and canonical rules |
|---|---|---|---|---|---|
| `abandoned_sequence` | decimal string | yes | no | `>= 0` | MUST equal the envelope `checkpoint_sequence`; the sequence is consumed and MUST NOT be reused. |
| `recovery_authorization` | 64-char lowercase hex | yes | no | 64 chars | Reference to independently verifiable, action- and scope-bound human authorization evidence; the digest alone is not authorization. |
| `damaged_bytes_digest` | 64-char lowercase hex | yes | no | 64 chars | SHA-256 of the preserved bytes that prevented reuse. |

The authorization artifact and its independent acceptance evidence MUST bind action `ABANDON_ALLOCATION`, `installation_id`, `database_id`, `operation_id`, `abandoned_sequence` and `damaged_bytes_digest`; the nonce MUST be unique to this action and consumed once. The artifact and evidence MUST be retained for independent verification. If any binding or approval cannot be verified, the sequence remains consumed and the `ABANDONED_ALLOCATION` record MUST NOT be accepted.

#### 4.9.8 `RECOVERY_EPOCH` payload

The recovery epoch is the first record of a new recovery journal. It MUST be authenticated by the authorizing key defined in §8.6.4; an unsigned or unverified recovery epoch MUST NOT be accepted.

| Field | Type / encoding | Req. | Null | Range / length | Validation and canonical rules |
|---|---|---|---|---|---|
| `epoch_id` | UUID string | yes | no | UUIDv4, 36 chars | MUST equal the envelope `epoch_id` and the reservation's `reserved_epoch_id`. |
| `recovery_epoch_level` | decimal string | yes | no | `1..3` | MUST be exactly one greater than the damaged predecessor level. This protocol defines no level reset. |
| `previous_verified_head_digest` | 64-char lowercase hex | yes | no | 64 chars | SHA-256 of the last verified committed head of the predecessor epoch; MUST match the reservation. |
| `quarantine_id` | 64-char lowercase hex | yes | no | 64 chars | §4.9.12 identity; MUST match the reservation's `quarantine_id`. |
| `quarantine_size` | decimal string | yes | no | `> 0` | Byte length of the preserved damaged journal. |
| `verified_prefix_digest` | 64-char lowercase hex | yes | no | 64 chars | SHA-256 over the canonical verified-prefix record bytes. |
| `damaged_bytes_digest` | 64-char lowercase hex | yes | no | 64 chars | SHA-256 over the preserved damaged trailing bytes. |
| `reserved_sequences` | array of decimal strings | yes | no (empty allowed) | each `>= 0`, unique | Epoch-scoped sequences permanently reserved because their allocation durability is uncertain; empty when the number of attempted allocations is unknown. |
| `uncertainty` | UTF-8 string | yes | no | non-empty | Explicit statement that records after the verified prefix are unverified and MUST NOT be reported as historical fact. |
| `prior_recovery_chain_digest` | 64-char lowercase hex | yes | no | 64 chars | SHA-256 over the canonical ordered list of prior `quarantine_id`/`epoch_id` pairs since the last trust root; makes erasure of prior recovery evidence detectable. |
| `reservation_id` | UUID string | yes | no | UUIDv4, 36 chars | MUST reference exactly one durable §4.9.13 reservation. |
| `recovery_key_id` | 64-char lowercase hex | yes | no | 64 chars | MUST equal the reservation's `authorizing_key_id` and identify an enrolled key that was `ACTIVE` at the last verified head. |
| `recovery_approval_id` | UUIDv4 string | yes | no | 36 chars | MUST equal the independently verified approval's `approval_id`. |
| `recovery_approval_digest` | 64-char lowercase hex | yes | no | 64 chars | MUST equal the authenticated canonical recovery-approval digest referenced by the reservation. |
| `acceptance_receipt_digest` | 64-char lowercase hex | yes | no | 64 chars | MUST identify the independently verifiable one-time acceptance receipt bound to this reservation. |
| `recovery_signature` | §5.5 signature encoding | yes | no | fixed by the key's `signature_encoding` | ECDSA P-256 over the §5.7 canonical bytes by `recovery_key_id`. |

Cross-field: a valid `RECOVERY_EPOCH` exists only when `reservation_id` resolves to a reservation whose `quarantine_id`, `reserved_epoch_id` and `authorizing_key_id` all match this payload (§8.6.4). A second validly signed epoch for the same `quarantine_id` is rejected (one-quarantine-to-one-epoch). `recovery_approval_id`, `recovery_approval_digest` and `acceptance_receipt_digest` MUST also match the independently verified approval, acceptance record and reservation. Human approval is an additional prerequisite; it does not replace `recovery_signature`.

#### 4.9.9 Rotation R1/R2 checkpoint `rotation` field

`rotation` is `null` or an object. Exactly the fields for its `phase` MUST be present; no other fields are permitted.

| Field | Type / encoding | Req. | Null | Range / length | Validation and canonical rules |
|---|---|---|---|---|---|
| `rotation_id` | UUIDv4 string | yes | no | 36 chars | Unique per installation; never reused (§7.3). |
| `phase` | enum (`INITIATE`, `COMPLETE`) | yes | no | exact enum | Determines which of the remaining fields are required. |
| `new_key_id` | 64-char lowercase hex | INITIATE only | no | 64 chars | MUST identify an enrolled key; prohibited when `phase = COMPLETE`. |
| `new_key_version` | decimal string | INITIATE only | no | `>= 1` | MUST equal the enrolled key's `key_version`; prohibited for `COMPLETE`. |
| `new_public_key_blob_type` | string | INITIATE only | no | `BCRYPT_ECCPUBLIC_BLOB` | Prohibited for `COMPLETE`. |
| `new_public_key_blob` | Base64 string | INITIATE only | no | valid Base64, decodes to the CNG ECC public blob | Its SHA-256 MUST equal `new_key_id`; prohibited for `COMPLETE`. |
| `old_key_id` | 64-char lowercase hex | COMPLETE only | no | 64 chars | MUST equal the `key_id` of the R1 checkpoint in the same rotation; prohibited for `INITIATE`. |

Cross-field: R1 and R2 MUST share one `rotation_id`; R2 MUST be signed by `new_key_id` and reference the `old_key_id` that signed R1 (§7.3).

#### 4.9.10 Revocation record

| Field | Type / encoding | Req. | Null | Range / length | Validation and canonical rules |
|---|---|---|---|---|---|
| `key_id` | 64-char lowercase hex | yes | no | 64 chars | MUST identify an enrolled key. |
| `revoked_utc` | UTC string | yes | no | ISO 8601 UTC | Not a trust anchor. |
| `reason` | enum (`COMPROMISE`, `RETIREMENT`, `OTHER`) | yes | no | exact enum | `COMPROMISE` triggers the fail-closed rules of §7.3. |
| `revocation_signature` | §5.5 signature encoding | yes | no | fixed by the signing key | ECDSA P-256 over the canonical record excluding `revocation_signature`, signed by a key that is `ACTIVE` at revocation time. |

#### 4.9.11 Offline approval record

All §4.7 fields are required; none are optional and no additional fields are permitted.

| Field | Type / encoding | Req. | Null | Range / length | Validation and canonical rules |
|---|---|---|---|---|---|
| `record_type` | string | yes | no | `OFFLINE_APPROVAL` | Exact value. |
| `approval_format_version` | decimal string | yes | no | `"1"` | Unsupported versions rejected. |
| `approval_id` | UUIDv4 string | yes | no | 36 chars | Unique per installation. |
| `approval_nonce` | lowercase hex string | yes | no | exactly 32 chars (128 bits) | Generated per §9.6.2; reuse with a different binding rejected. |
| `checkpoint_head_digest` | 64-char lowercase hex | yes | no | 64 chars | MUST equal the proposal's trusted head digest. |
| `checkpoint_sequence` | decimal string | yes | no | `>= 0` | MUST equal the proposal's trusted head sequence. |
| `database_id` | UUID string | yes | no | 36 chars | Must match the proposal. |
| `installation_id` | UUID string | yes | no | 36 chars | Must match the proposal. |
| `key_id` | 64-char lowercase hex | yes | no | 64 chars | Must match the proposal. |
| `previous_anchor_digest` | 64-char lowercase hex | yes | no | 64 chars | Links the approval chain. |
| `approver_id` | UTF-8 string | yes | no | 1..256 chars | MUST resolve to an authorized human in the identified registry; the field alone is not proof of identity or approval. |
| `authorization_registry_id` | UTF-8 string | yes | no | 1..256 chars | Identifies the independently verifiable identity/authorization registry. |
| `authorization_registry_version` | UTF-8 string | yes | no | 1..128 chars | Identifies the registry state used for verification. |
| `authentication_method_id` | UTF-8 string | yes | no | 1..128 chars | MUST identify a deployment-approved method that authenticates the human and exact approval contents. |
| `authentication_evidence` | method-specific strict object | yes | no | schema defined by the registered method | MUST independently authenticate the human's assent to the exact canonical approval. |
| `authority_id` | UTF-8 string | yes | no | 1..256 chars | Identifies the independent approval/nonce authority. |
| `authority_receipt_id` | UTF-8 string | yes | no | 1..256 chars | Unique idempotent receipt identifier. |
| `authority_receipt` | method-specific strict object | yes | no | schema defined by the registered method | MUST attest that the exact approval and nonce were accepted and consumed. |
| `authority_receipt_digest` | 64-char lowercase hex | yes | no | 64 chars | Digest of the canonical receipt; reference only, not authentication. |
| `approved_utc` | UTC string | yes | no | ISO 8601 UTC | Operator approval time; not a trust anchor. |
| `expires_utc` | UTC string | yes | no | ISO 8601 UTC later than `approved_utc` | MUST be covered by authentication evidence; receipt acceptance MUST precede expiry. |
| `approval_digest` | 64-char lowercase hex | yes | no | 64 chars | MUST equal the digest of the canonical approval core defined in §4.7; authentication evidence and the authority receipt MUST bind it. |
| `approval_checksum` | 64-char lowercase hex | yes | no | 64 chars | SHA-256 of the canonical JSON excluding `approval_checksum`; integrity only, not authentication. |

The authority receipt MUST independently bind `authority_id`, `authority_receipt_id`, `approval_id`, `approval_digest`, `approval_nonce`, registry id/version, the complete proposal scope, `approved_utc`, `expires_utc`, its acceptance time and terminal nonce state `CONSUMED`. The verifier MUST confirm receipt authenticity, registry authorization, and acceptance before expiry.

#### 4.9.12 Quarantine evidence

Canonical JSON (§5.2). This object is the durable description of a damaged journal; its hash is the quarantine identity.

| Field | Type / encoding | Req. | Null | Range / length | Validation and canonical rules |
|---|---|---|---|---|---|
| `journal_identity` | 64-char lowercase hex | yes | no | 64 chars | SHA-256 of canonical JSON `{"database_id": <uuid>, "installation_id": <uuid>, "journal_id": <string>}`. |
| `journal_size` | decimal string | yes | no | `> 0` | Byte length of the preserved journal. |
| `verified_prefix_digest` | 64-char lowercase hex | yes | no | 64 chars | SHA-256 over the canonical verified-prefix record bytes. |
| `damaged_bytes_digest` | 64-char lowercase hex | yes | no | 64 chars | SHA-256 over the preserved damaged trailing bytes. |
| `first_detected_utc` | UTC string | yes | no | ISO 8601 UTC | First detection time. |
| `preserved_location` | UTF-8 string | yes | no | 1..512 chars | Location of the immutable preserved copy; MUST be outside the writable working journal path. |
| `evidence_checksum` | 64-char lowercase hex | yes | no | 64 chars | SHA-256 of the canonical JSON excluding `evidence_checksum`. |

`quarantine_id = SHA-256(canonical_json_bytes)` of this object excluding `evidence_checksum`. The evidence MUST be written durably to the recovery reservation ledger before any reservation references it (§8.6.4).

#### 4.9.13 `RECOVERY_RESERVATION` record

A `RECOVERY_RESERVATION` is a journal record (§8.1) stored in the durable recovery reservation ledger. It durably binds exactly one quarantine to exactly one reserved epoch id. Envelope: §4.9.2 with `record_type = "RECOVERY_RESERVATION"`.

| Field | Type / encoding | Req. | Null | Range / length | Validation and canonical rules |
|---|---|---|---|---|---|
| `reservation_id` | UUIDv4 string | yes | no | 36 chars | Globally unique per installation; never reused, including after a torn record (§8.6.5). |
| `quarantine_id` | 64-char lowercase hex | yes | no | 64 chars | MUST match a durable §4.9.12 quarantine-evidence record. |
| `reserved_epoch_id` | UUIDv4 string | yes | no | 36 chars | The epoch id reserved; a `RECOVERY_EPOCH` MUST reference exactly this value. |
| `recovery_epoch_level` | decimal string | yes | no | `1..3` | Level of the successor epoch being reserved. |
| `authorizing_key_id` | 64-char lowercase hex | yes | no | 64 chars | MUST identify the enrolled key that was `ACTIVE` at the last verified head. |
| `previous_verified_head_digest` | 64-char lowercase hex | yes | no | 64 chars | MUST match the last verified committed head. |
| `recovery_approval_id` | UUIDv4 string | yes | no | 36 chars | MUST resolve to an accepted, unexpired §4.9.19 approval for this exact reservation. |
| `recovery_approval_digest` | 64-char lowercase hex | yes | no | 64 chars | MUST match the independently authenticated approval object. |
| `acceptance_receipt_digest` | 64-char lowercase hex | yes | no | 64 chars | MUST match the independently verified §4.9.20 acceptance receipt. |
| `reservation_expires_utc` | UTC string | yes | no | ISO 8601 UTC | MUST be no later than the approval's `expires_utc`; after expiry, the reservation MUST NOT be resumed. |
| `supersedes_reservation_id` | UUIDv4 string | no | yes | 36 chars | Required for a human-authorized superseding reservation after a torn, expired or otherwise unusable unconsumed reservation; MUST reference a non-consumed reservation for the same quarantine. |
| `reservation_signature` | §5.5 signature encoding | yes | no | fixed by the authorizing key | ECDSA P-256 over the §5.8 canonical bytes by `authorizing_key_id`. |

Cross-field: for each `quarantine_id`, at most one reservation may become `CONSUMED` (§8.6.4). Superseding reservations MAY exist but MUST NOT produce a second accepted epoch for the same quarantine.

#### 4.9.17 `SIGNING_STARTED` payload

This append-only record MUST be durably appended before invoking the signer. Its envelope `operation_id` identifies the one permitted signing attempt for the pending operation. It records that the attempt is consumed; it does not prove that the signer completed.

| Field | Type / encoding | Req. | Null | Range / length | Validation and canonical rules |
|---|---|---|---|---|---|
| `pending_record_digest` | 64-char lowercase hex | yes | no | 64 chars | SHA-256 of the canonical pending journal record including its checksum; MUST identify exactly one `PENDING_TRANSITION`. |
| `checkpoint_canonical_sha256` | 64-char lowercase hex | yes | no | 64 chars | MUST equal the pending record and the canonical checkpoint digest. |
| `key_id` | 64-char lowercase hex | yes | no | 64 chars | MUST equal the pending checkpoint's enrolled signing key. |

Only one `SIGNING_STARTED` record is permitted per operation. Once durable, the private-key signing operation MUST NOT be executed again for that operation. A retry MAY retrieve the exact original result only when durable signer state proves it is the same result; otherwise the outcome is unknown, the sequence is consumed, and the operation MUST fail closed.

#### 4.9.18 `SIGNED_TRANSITION` payload

This append-only record contains the signature durably. The checkpoint signature is over the exact canonical checkpoint, not this journal payload; the record checksum protects framing/integrity only.

| Field | Type / encoding | Req. | Null | Range / length | Validation and canonical rules |
|---|---|---|---|---|---|
| `signing_started_record_digest` | 64-char lowercase hex | yes | no | 64 chars | MUST identify the unique durable `SIGNING_STARTED` record for this operation. |
| `pending_record_digest` | 64-char lowercase hex | yes | no | 64 chars | MUST equal the pending record digest in `SIGNING_STARTED`. |
| `checkpoint_canonical_sha256` | 64-char lowercase hex | yes | no | 64 chars | MUST equal the digest of the exact stored canonical checkpoint. |
| `key_id` | 64-char lowercase hex | yes | no | 64 chars | MUST equal the key in `SIGNING_STARTED`, the pending record and the checkpoint. |
| `signature_algorithm` | string | yes | no | `ECDSA_P256_SHA256` | MUST match the signed checkpoint and enrolled-key record. |
| `signature_encoding` | string | yes | no | exact §5.5 encoding identifier | MUST match the checkpoint and enrolled-key record. |
| `checkpoint_signature` | §5.5 encoding | yes | no | fixed by `signature_encoding` | MUST verify against the exact canonical checkpoint and enrolled public key. |

At most one distinct `SIGNED_TRANSITION` is valid for an operation. Exact duplicate records are idempotent under §8.5; differing signatures or bindings for the same operation are conflicts and MUST fail closed.

#### 4.9.19 `RECOVERY_APPROVAL` artifact

This canonical artifact is authenticated by an approved human-authentication method independent of the Trust Anchor signer. It is not a journal record. The authentication evidence MUST attest to the exact canonical approval core. `approval_digest` is the SHA-256 digest of that core, excluding `approval_digest` and `authentication_evidence`; it is a reference, not proof of approval.

| Field | Type / encoding | Req. | Null | Range / length | Validation and canonical rules |
|---|---|---|---|---|---|
| `approval_format_version` | decimal string | yes | no | `"1"` | Unsupported versions rejected. |
| `approval_id` | UUIDv4 string | yes | no | 36 chars | Issued by the approval authority; globally unique in the trust context and never reused. |
| `approval_nonce` | lowercase hex string | yes | no | 32 chars (128 bits) | Issued by the approval authority; one-time and never reused. |
| `approver_id` | UTF-8 string | yes | no | 1..256 chars | MUST resolve to an active, authorized human identity in the referenced registry. |
| `approver_role` | string | yes | no | `RECOVERY_AUTHORIZER` | MUST be currently authorized for this exact recovery scope. |
| `authorization_registry_id` | UTF-8 string | yes | no | 1..256 chars | Identifies the independently verifiable identity/authorization registry. |
| `authorization_registry_version` | UTF-8 string | yes | no | 1..128 chars | Identifies the registry state used for verification; stale or unverifiable states are rejected. |
| `authentication_method_id` | UTF-8 string | yes | no | 1..128 chars | MUST identify a deployment-approved method meeting §8.6.4. |
| `authentication_evidence` | method-specific strict object | yes | no | schema defined by the registered method | MUST independently authenticate the human and attest to `approval_digest`; identity strings and checksums alone are insufficient. |
| `action` | string | yes | no | `CREATE_RECOVERY_EPOCH` | No other action is authorized by this artifact. |
| `quarantine_id` | 64-char lowercase hex | yes | no | 64 chars | MUST match the preserved quarantine evidence. |
| `previous_verified_head_digest` | 64-char lowercase hex | yes | no | 64 chars | MUST match the independently verified predecessor head. |
| `reservation_id` | UUIDv4 string | yes | no | 36 chars | Preallocated proposal identity; MUST be unique and bound to this approval. |
| `reserved_epoch_id` | UUIDv4 string | yes | no | 36 chars | Preallocated proposal identity; MUST be unique and bound to this approval. |
| `recovery_epoch_level` | decimal string | yes | no | `1..3` | MUST equal the exact authorized successor level. |
| `scope` | string | yes | no | `ONE_RECOVERY_EPOCH_FOR_BOUND_QUARANTINE` | Authorizes only the bound quarantine, predecessor, reservation, epoch and level; MUST NOT authorize genesis, execution or a different recovery. |
| `supersedes_reservation_id` | UUIDv4 string | no | yes | 36 chars | Required only when superseding a non-consumed reservation; MUST identify the exact reservation being superseded. |
| `approved_utc` | UTC string | yes | no | ISO 8601 UTC | MUST be covered by authentication evidence and checked against a trusted time source. |
| `expires_utc` | UTC string | yes | no | ISO 8601 UTC later than `approved_utc` | MUST be covered by authentication evidence and remain valid when the reservation is created. |
| `approval_digest` | 64-char lowercase hex | yes | no | 64 chars | Derived from the canonical core as specified above; the authentication evidence MUST cover it. |

The authentication method MUST define canonical bytes and evidence validation without ambiguity. Its registry state, identity proof, role, expiry, revocation status and authentication evidence MUST be independently verifiable. No identity field, digest, checksum, write-protected medium or Trust Anchor system-key signature alone authenticates this human approval.

#### 4.9.20 `APPROVAL_ACCEPTED` payload

This record is appended to the recovery reservation ledger only after the independent approval authority has atomically accepted the approval and consumed its nonce. It preserves the exact artifact and verifiable receipt reference; a local checksum is not the receipt's authentication.

| Field | Type / encoding | Req. | Null | Range / length | Validation and canonical rules |
|---|---|---|---|---|---|
| `approval_id` | UUIDv4 string | yes | no | 36 chars | MUST equal the approval artifact. |
| `approval_digest` | 64-char lowercase hex | yes | no | 64 chars | MUST equal the authenticated canonical approval digest. |
| `approval_nonce` | lowercase hex string | yes | no | 32 chars | MUST equal the consumed one-time nonce; one accepted record per nonce. |
| `authority_id` | UTF-8 string | yes | no | 1..256 chars | Identifies the independent approval/nonce authority. |
| `authority_receipt_id` | UTF-8 string | yes | no | 1..256 chars | Unique idempotent receipt identifier. |
| `authority_receipt` | method-specific strict object | yes | no | schema defined by the registered method | MUST attest that this exact approval and nonce were accepted/consumed and bind the full recovery scope. |
| `authority_receipt_digest` | 64-char lowercase hex | yes | no | 64 chars | Digest of the canonical receipt; reference only, not authentication. |
| `authorization_registry_id` | UTF-8 string | yes | no | 1..256 chars | MUST equal the approval artifact. |
| `authorization_registry_version` | UTF-8 string | yes | no | 1..128 chars | MUST equal the state used by the verifier and receipt. |
| `quarantine_id` | 64-char lowercase hex | yes | no | 64 chars | MUST equal the approval artifact and preserved evidence. |
| `previous_verified_head_digest` | 64-char lowercase hex | yes | no | 64 chars | MUST equal the approval artifact and verified predecessor. |
| `reservation_id` | UUIDv4 string | yes | no | 36 chars | MUST equal the approval artifact and later reservation. |
| `reserved_epoch_id` | UUIDv4 string | yes | no | 36 chars | MUST equal the approval artifact and later epoch. |
| `recovery_epoch_level` | decimal string | yes | no | `1..3` | MUST equal the approved level. |
| `scope` | string | yes | no | `ONE_RECOVERY_EPOCH_FOR_BOUND_QUARANTINE` | MUST equal the approved scope. |
| `accepted_utc` | UTC string | yes | no | ISO 8601 UTC | Receipt time; validated against the trusted time policy. |
| `expires_utc` | UTC string | yes | no | ISO 8601 UTC | MUST equal the approval expiry; acceptance MUST precede expiry. |

The full approval artifact, authentication evidence, authority receipt and verification evidence MUST be retained immutably or by independently verifiable references. A record is authoritative only when the receipt and registry state independently verify.

#### 4.9.21 Recovery approval authority receipt

The independent authority's receipt MUST bind `authority_id`, `authority_receipt_id`, `approval_id`, `approval_digest`, `approval_nonce`, `authorization_registry_id`, `authorization_registry_version`, `quarantine_id`, `previous_verified_head_digest`, `reservation_id`, `reserved_epoch_id`, `recovery_epoch_level`, `scope`, `accepted_utc`, `expires_utc` and the terminal nonce state `CONSUMED`. The deployment-approved authentication method MUST make the receipt independently verifiable and rollback-resistant, and MUST support idempotent retrieval of the same receipt. An equivalent independently controlled physical register and freshness reference MAY be used; write protection without independently verifiable identity, scope and nonce-consumption evidence is insufficient.

The receipt is not a Trust Anchor system-key signature. The approval authority MUST fail closed if its identity registry, receipt, current revocation state, freshness, or nonce-consumption state cannot be verified.

#### 4.9.14 Custody register genesis record

The genesis entry authorizes the first register. Canonical JSON (§5.2); it is recorded in the register and in the independent physical custody reference (§7.9.2).

| Field | Type / encoding | Req. | Null | Range / length | Validation and canonical rules |
|---|---|---|---|---|---|
| `entry_type` | string | yes | no | `CUSTODY_GENESIS` | Exact value. |
| `register_id` | UUIDv4 string | yes | no | 36 chars | Identifies the register; distinct from `medium_id`. |
| `register_sequence` | decimal string | yes | no | `"1"` | Genesis sequence. |
| `medium_id` | UTF-8 string | yes | no | 1..256 chars | First authoritative medium. |
| `trust_store_generation` | decimal string | yes | no | `"1"` | First generation. |
| `trust_store_digest` | 64-char lowercase hex | yes | no | 64 chars | SHA-256 of the genesis trust-store generation record. |
| `previous_register_digest` | 64-char lowercase hex | yes | yes | 64 chars or null | MUST be `null` for genesis. |
| `authorizing_officer_id` | UTF-8 string | yes | no | 1..256 chars | Role identity authorizing genesis. |
| `custodian_id` | UTF-8 string | yes | no | 1..256 chars | Role identity maintaining the register. |
| `committed_utc` | UTC string | yes | no | ISO 8601 UTC | Genesis commitment time. |
| `entry_signature` | §5.5 signature encoding | yes | no | fixed by the authorizing officer's credential | Authenticates the genesis entry to the independently controlled authorizing officer, not to the application. |

#### 4.9.15 Custody register entry

Appended by the custodian for each newly accepted trust-store generation. Write-once; never rewritten.

| Field | Type / encoding | Req. | Null | Range / length | Validation and canonical rules |
|---|---|---|---|---|---|
| `entry_type` | string | yes | no | `CUSTODY_ENTRY` | Exact value. |
| `register_id` | UUIDv4 string | yes | no | 36 chars | MUST equal the active register's `register_id`. |
| `register_sequence` | decimal string | yes | no | `>= 2` | Exactly one greater than the previous entry in the same register. |
| `medium_id` | UTF-8 string | yes | no | 1..256 chars | Medium carrying the accepted generation. |
| `trust_store_generation` | decimal string | yes | no | `>= 2` | MUST equal the generation on the presented medium and be greater than the previous entry's value. |
| `trust_store_digest` | 64-char lowercase hex | yes | no | 64 chars | MUST equal the §4.9.1 digest of the presented generation record. |
| `previous_register_digest` | 64-char lowercase hex | yes | no | 64 chars | SHA-256 of the canonical previous entry including its `entry_signature`. |
| `custodian_id` | UTF-8 string | yes | no | 1..256 chars | MUST match the custodian identity bound at genesis/replacement. |
| `committed_utc` | UTC string | yes | no | ISO 8601 UTC | Acceptance time. |
| `entry_signature` | §5.5 signature encoding | yes | no | fixed by the custodian credential | Authenticates the entry to the custodian role; application-written entries are invalid. |

#### 4.9.16 Custody register replacement/transition record

Authorizes replacement of a register (or of the authoritative medium) while preserving the prior register head.

| Field | Type / encoding | Req. | Null | Range / length | Validation and canonical rules |
|---|---|---|---|---|---|
| `entry_type` | string | yes | no | `REGISTER_TRANSITION` | Exact value. |
| `register_id` | UUIDv4 string | yes | no | 36 chars | The NEW register identity. |
| `predecessor_register_id` | UUIDv4 string | yes | no | 36 chars | The retired register identity; MUST differ from `register_id`. |
| `predecessor_register_head_digest` | 64-char lowercase hex | yes | no | 64 chars | SHA-256 of the last valid entry of the predecessor register; proves the prior accepted head is preserved. |
| `register_sequence` | decimal string | yes | no | `"1"` | First entry of the new register. |
| `medium_id` | UTF-8 string | yes | no | 1..256 chars | New authoritative medium. |
| `trust_store_generation` | decimal string | yes | no | `>= 1` | Generation carried forward; MUST NOT be lower than the predecessor head's generation. |
| `trust_store_digest` | 64-char lowercase hex | yes | no | 64 chars | Digest of the carried-forward generation record. |
| `authorizing_officer_id` | UTF-8 string | yes | no | 1..256 chars | Authorizing officer identity. |
| `custodian_id` | UTF-8 string | yes | no | 1..256 chars | Custodian identity. |
| `committed_utc` | UTC string | yes | no | ISO 8601 UTC | Transition time. |
| `entry_signature` | §5.5 signature encoding | yes | no | fixed by the authorizing officer's credential | Authenticates the transition; also recorded in the independent physical custody reference. |

Every field that affects a security decision is covered by the canonical object that is hashed or signed. Unkeyed checksums are integrity only and MUST NOT be described as authentication.

---

## 5. Canonicalization and cryptographic contract

### 5.1 Two distinct constructions

The event hash and the checkpoint signature use different constructions and MUST NOT be mixed.

- **Event hash:** the binary preimage defined in `TECHNICAL_SPEC.md` §12.3, beginning with `"ORIGIN-TRADER-EVENT\0"`.
- **Checkpoint signature:** JCS canonical JSON with a separate domain prefix, defined below.

### 5.2 Checkpoint canonical bytes

The canonical checkpoint representation MUST be RFC 8785 JCS canonical JSON of the checkpoint object excluding the `signature` field, encoded as UTF-8 with sorted keys and no insignificant whitespace. Counters MUST be decimal strings (§4).

### 5.2.1 Manifest canonical bytes

The manifest canonical bytes are the RFC 8785 JCS canonical JSON of the manifest object defined in §4.1, encoded as UTF-8 with sorted keys and no insignificant whitespace. The manifest MUST be canonicalized independently of the checkpoint object. All counters and sequence numbers MUST be decimal strings (§4); JSON numbers MUST NOT be used. Only JSON objects, arrays, strings, booleans and null are permitted as values. `manifest_canonical_sha256` MUST be SHA-256 over exactly these bytes. No other representation (compact JSON, insertion-ordered JSON, numeric JSON numbers, or an application re-serialization) is permitted. The checkpoint field `manifest_canonical_sha256` is bound to this digest and to no other manifest representation.

### 5.3 Domain separation

The domain prefix MUST be the exact byte string:

```text
b"ORIGIN-TRADER-BACKUP-CHECKPOINT-v1\x00"
```

The `signature_domain` field inside the object MUST equal `ORIGIN-TRADER-BACKUP-CHECKPOINT-v1`.

### 5.4 Digest and signing

The signer MUST compute exactly one digest:

```text
digest = SHA-256(domain_prefix || canonical_checkpoint_bytes)
```

The signer MUST pass the 32-byte `digest` to Windows CNG `NCryptSignHash` with the ECDSA P-256 algorithm, `pPaddingInfo = NULL` and `dwFlags = 0`. CNG signs the supplied digest; the signer MUST NOT hash the input again.

The verifier MUST recompute the same digest and verify with `NCryptVerifySignature` using the public key identified by `key_id`.

### 5.5 Signature encoding

The signature encoding returned by the selected CNG provider MUST be fixed by an implementation acceptance test (§13, gate 1). The checkpoint MUST record `signature_encoding`. The default intended encoding is fixed-width big-endian `r || s` (32 bytes each for P-256), recorded as `IEEE_P1363_RS`; if the provider returns ASN.1 DER, it MUST be recorded as `ASN1_DER` and converted consistently. **This property is an implementation gate and MUST NOT be asserted as verified until the gate passes.**

### 5.6 Key identity and fingerprint

The fingerprint input MUST be the exact CNG ECC public key blob exported with `NCryptExportKey(..., BCRYPT_ECCPUBLIC_BLOB, ...)`. `key_id = SHA-256(public_key_blob_bytes)` over those exact bytes, lowercase hex. The key record MUST bind `public_key_blob_type = "BCRYPT_ECCPUBLIC_BLOB"`, `signature_algorithm = "ECDSA_P256_SHA256"`, `key_version` and `signature_encoding`. The same P-256 public key MUST produce exactly one deterministic `key_id` under this protocol. Fixed test vectors MUST cover the blob export and the fingerprint.

### 5.7 Recovery-epoch canonical bytes

The canonical recovery-epoch representation MUST be RFC 8785 JCS canonical JSON of the `RECOVERY_EPOCH` payload (§4.9.8) excluding `recovery_signature`, encoded as UTF-8 with sorted keys and no insignificant whitespace. All counters MUST be decimal strings; JSON numbers MUST NOT be used. The domain prefix MUST be the exact byte string:

```text
b"ORIGIN-TRADER-BACKUP-RECOVERY-EPOCH-v1\x00"
```

The signature digest is `SHA-256(domain_prefix || canonical_recovery_epoch_bytes)`, signed and verified with the §5.4 CNG contract using `recovery_key_id`.

### 5.8 Recovery-reservation canonical bytes

The canonical reservation representation MUST be RFC 8785 JCS canonical JSON of the `RECOVERY_RESERVATION` payload (§4.9.13) excluding `reservation_signature`, encoded as UTF-8 with sorted keys and no insignificant whitespace. The domain prefix MUST be the exact byte string:

```text
b"ORIGIN-TRADER-BACKUP-RECOVERY-RESERVATION-v1\x00"
```

The signature digest is `SHA-256(domain_prefix || canonical_reservation_bytes)`, signed and verified with the §5.4 CNG contract using `authorizing_key_id`.

---

## 6. Checkpoint generation and lifecycle

### 6.1 Transition sequence

1. **Reserve:** the trusted-state authority acquires the durable per-database operation lock and consumes an `attempt_sequence`.
2. **Create:** the coordinator creates the backup under the SQLite migration write reservation.
3. **Verify:** the backup is independently verified (schema, watermark, rows, WAL checkpoint, sidecars, ACL inheritance).
4. **Finalize manifest.**
5. **Allocate and prepare:** the trusted-state authority selects `checkpoint_sequence = last_allocated_checkpoint_sequence + 1`, writes and flushes a durable `SEQUENCE_ALLOCATION` journal record carrying the sequence, then writes the durable pending transition containing the exact checkpoint payload.
6. **Authorize:** the trusted-state authority validates the transition (§6.2) and records a durable authorization.
7. **Start signing:** append and flush one `SIGNING_STARTED` record for the operation before invoking the signer. This consumes the one signing attempt.
8. **Sign and record:** the signer re-validates and signs the exact payload; append and flush the immutable `SIGNED_TRANSITION` record containing the signature. Independently re-read and verify it before proceeding.
9. **Commit:** append and flush `COMMITTED_HEAD`, referencing the verified `SIGNED_TRANSITION` record digest. Then update the rebuildable head cache. Report success only after durable commit.
10. **Offline approval:** the operator exports and approves the offline anchor (§9); this is separate from checkpoint authorization and recovery approval.

### 6.2 Pre-signing validation

Before signing, both the trusted-state authority and the signer MUST validate: checkpoint format, domain and field grammar; `database_id` and `event_stream_id`; `checkpoint_sequence > trusted_head.checkpoint_sequence` and `checkpoint_sequence == last_allocated_checkpoint_sequence + 1`; `previous_checkpoint_digest == trusted_head.checkpoint_digest`; `manifest_canonical_sha256` against the actual backup; `key_id` and `key_version`; the authorization nonce; and replay status.

A signature MUST NOT be released before a durable authorization exists, and MUST NOT be treated as a committed checkpoint before the trusted head is durably committed.

### 6.3 Idempotency and conflicts

A repeated request for the same `operation_id` and payload digest MUST return the previously committed state. A request with the same `checkpoint_sequence` but a different digest MUST be rejected as `CONFLICT`. A request older than the trusted head MUST be rejected as `STALE`.

### 6.4 Operation lock and recovery

The operation lock MUST be durable protocol state in the protected store, not merely a process lock. It MUST bind to exactly one `operation_id` and its pending record.

1. **Startup detection.** On startup the trusted-state authority MUST read the durable lock and its bound pending record before accepting any new transition.
2. **Ownership identification.** The lock owner is the `operation_id` recorded in the lock. A process that does not hold the lock MUST NOT take ownership until the previous lock is resolved.
3. **Resume.** If the bound pending record has a valid durable authorization and a valid `SIGNED_TRANSITION` whose record, signature and checkpoint digest bindings verify, and the expected next operation is consistent, the transition MAY resume at the commit step.
4. **Abort or unknown outcome.** If signing has not started, an incomplete or unauthorized transition MAY be aborted with an `ABORTED_TRANSITION` record. If `SIGNING_STARTED` is durable but no valid `SIGNED_TRANSITION` exists, the signing result is unknown: the signer MUST NOT be invoked again for that operation, and the sequence MUST NOT be reused.
5. **Human approval.** If the pending state is ambiguous, or signature/commit state cannot be established, the system MUST fail closed. Any human approval to resolve the operation MUST be independently authenticated and bound to that exact operation and resolution scope; an approval digest alone is insufficient.
6. **No silent clearing.** A stale lock MUST NOT be cleared without resolving the bound pending operation.
7. **Concurrent processes.** A competing process MUST be rejected while the lock is held or unresolved.

---

## 7. Signing authority and Windows CNG key security

### 7.1 Authority separation

The signer MUST be a separate component from the trusted-state authority and the coordinator. The signer MUST NOT have database write access or trading authority. Its only signing operations are the strictly validated checkpoint transition, trust-store generation, revocation, `RECOVERY_RESERVATION` and `RECOVERY_EPOCH` workflows defined by this protocol. It MUST NOT accept arbitrary caller-supplied digests or messages.

The human recovery authorizer MUST NOT be the recovery operator or the controller of the signing operation for that recovery, and MUST NOT control the approval evidence being attested. The custodian and independent custody officer MUST remain separate; the custody officer MUST NOT operate the application during recovery. Deployment policy MUST name role holders and permitted combinations and MUST prohibit self-approval. Human approval and cryptographic signing authority are distinct controls.

### 7.2 Key lifecycle

- Keys MUST be user-scoped and non-exportable. Machine-scoped DPAPI MUST NOT be used.
- The provider MUST be one of: `Microsoft Software Key Storage Provider` (default) or `Microsoft Platform Crypto Provider` (TPM, optional). The provider name MUST be recorded and verified against this set at runtime; a non-allowed provider MUST cause fail-closed rejection. A hardware-backed provider MUST NOT be assumed.
- The public key MUST be exportable for verification; the private key MUST NOT be exportable.
- Runtime verification MUST check provider name, key type, export policy, key usage and UI policy.

### 7.3 Key rotation, revocation and key loss

Rotation uses two chained checkpoints and MUST be represented exactly as follows. No other multi-signature or dual-sign representation is permitted.

1. **Enroll the new key first.** The new key is generated and enrolled through §7.5, including independent fingerprint verification. The new key is `ACTIVE` only after enrollment.
2. **INITIATE checkpoint R1.** Signed by the old key. `checkpoint_sequence = N`, `key_id = old_key_id`, `rotation = {rotation_id, phase: "INITIATE", new_key_id, new_key_version, new_public_key_blob_type, new_public_key_blob}`. `previous_checkpoint_digest` links to the trusted head.
3. **COMPLETE checkpoint R2.** Signed by the new key. `checkpoint_sequence = N+1`, `key_id = new_key_id`, `rotation = {rotation_id, phase: "COMPLETE", old_key_id}`. `previous_checkpoint_digest` links to R1.
4. The new key MUST be enrolled before R1 is signed. R1 and R2 MUST chain in that order. R2 MUST reference the same `rotation_id` as R1 and the `old_key_id` that signed R1.

Verifier rules:

- Accept R1 only if it is signed by an enrolled `ACTIVE` old key and the referenced new key is enrolled.
- Accept R2 only if it is signed by the enrolled new key referenced by R1, with a matching `rotation_id` and `old_key_id`.
- Until R2 is committed, the old key remains authoritative and checkpoints signed by the new key MUST be rejected.
- An incomplete rotation (R1 committed, R2 absent) MUST fail closed for new-key checkpoints. The operator MUST complete or explicitly abort the rotation. Aborting an initiated rotation requires explicit human approval and leaves the old key authoritative.
- If the old key is unavailable or compromised, continuity is broken. A new key may be enrolled only with separate human authorization; this protocol does not define or authorize new-trust genesis. Prior history MUST NOT be reported as verified under the new key, and a new root requires a separately reviewed and approved design.

**Rotation identifier.** `rotation_id` MUST be a UUIDv4 generated by the trusted-state authority at rotation initiation. Uniqueness scope is per database/installation. Completed and aborted rotation ids MUST be persisted in the journal and MUST NOT be reused. A duplicate or conflicting `rotation_id` MUST be rejected; R1 and R2 from different rotations MUST NOT be combined. Replayed R1/R2 records are rejected by the `checkpoint_sequence` and chain-linkage checks.

**Rotation durability.** The `rotation_id` MUST be durably reserved in the journal before R1 is signed. If a crash occurs after ID generation but before the reservation is durable, the ID was never used and MAY be regenerated; if the reservation is durable but R1 is absent, the rotation is indeterminate and the ID MUST NOT be reused. An uncertain initiation fails closed under §8.6 and MUST NOT silently become a completed rotation. An indeterminate rotation is recorded as an `ABORTED_TRANSITION` or a recovery-epoch uncertainty; it MUST NOT fall back to an old or revoked key. Trust-store generation updates and checkpoint R1/R2 transitions are consistent because the new key is enrolled but not authoritative until R2 commits; a trust-store generation rollback is handled by §7.8 and §7.9.

**Revocation during an incomplete rotation.** If the old key is revoked while R1 is committed and R2 is absent, the system MUST fail closed: no key is authoritative and all checkpoints are rejected. The operator MUST either complete R2 under a human-approved procedure (only if the old key is available and the revocation is held or reversed) or remain halted pending a separately reviewed and approved new-trust design. No implicit fallback to the new key is permitted. A crash during the abort of an initiated rotation leaves the old key authoritative until the abort record is durable; a torn abort record fails closed. Conflicting revocation and rotation records fail closed and require human resolution.

Revocation MUST mark the key `REVOKED`; verification MUST reject it. Key loss MAY make protected material unavailable; recovery MUST be explicit and MUST NOT silently substitute a new key.

### 7.4 Same-user limitation

Non-exportability prevents key export, not authorized use. Same-user malware MAY invoke the signer. The signer MUST validate the actual backup digest and the transition; residual risk remains.

### 7.5 Independent public-key enrollment and trust establishment

A public key supplied by a journal, backup, manifest, checkpoint or export MUST NOT establish its own trust. Trust is established only by operator enrollment.

The initial trust state MUST be `UNENROLLED`; key availability MUST NOT establish trust. Key generation and enrollment each require a separate explicit human authorization verified under the independent approval requirements in §8.6.4 and §9.6.1. Enrollment alone does not establish continuity with a previously trusted state. Trust genesis requires its own separate, explicit human authorization and MUST NOT be performed by recovery.

1. **Controlled generation.** A signing key is generated in a controlled environment. The key record binds `key_id`, `key_version`, `signature_algorithm`, `signature_encoding`, `public_key_blob_type`, `provider_name`, `public_key_blob`, `created_utc`, `status` and `installation_id`.
2. **Exact export.** The public key is exported with `NCryptExportKey(..., BCRYPT_ECCPUBLIC_BLOB, ...)`. The exact blob bytes are the fingerprint input (§5.6).
3. **Independent fingerprint verification.** Before enrollment, the operator MUST verify the `key_id` fingerprint through an out-of-band channel independent of the local filesystem and network path used by the application (for example a trusted console display, a separate device, or physical handoff). The operator MUST NOT rely on the application to display the fingerprint for enrollment.
4. **Protected storage.** The enrolled key record MUST be stored in the protected local trust store and in the offline trust store.
5. **Verification rule.** A verifier MUST accept a checkpoint signature only when `key_id` matches an enrolled key whose `status` is `ACTIVE`, or a valid rotation path as defined in §7.3. A key that is not enrolled, is `RETIRED` (except as an old signer in a rotation transition), or is `REVOKED` MUST be rejected.
6. **Rotation and revocation.** New keys are enrolled through this procedure. Rotation uses the old-key-signed transition in §7.3. Revocation marks the key `REVOKED`; verification rejects it.
7. **Lost enrollment record.** If the enrolled key record is lost or damaged, continuity is broken. The system MUST fail closed and preserve evidence. Re-enrolling a key requires explicit human authorization, but enrollment alone does not establish a new trust epoch. This protocol defines no trust-genesis record; a new root requires a separately reviewed and approved design. A self-consistent chain signed by a replacement key MUST NOT be accepted as continuous history.
8. **Test vectors.** Fixed vectors MUST cover enrollment, fingerprint verification, rejection of unenrolled keys, rotation and revocation.

### 7.6 Trust-store authority and disagreement

The independent offline trust store is authoritative for enrolled keys, rotation records and offline anchors. The protected local trust store is a working copy.

- On startup and before accepting a checkpoint, the local trust store MUST be compared against the offline trust store when the offline store is available. Disagreement MUST fail closed; the local application MUST NOT silently select whichever key record is convenient.
- If the offline store is missing, damaged or unavailable, the system MUST fail closed for authenticity decisions. The local store MUST NOT be treated as independent authority against a same-user attacker; it MAY be restored only from a separately retained trusted copy that independently verifies. If no such copy exists, this protocol does not authorize re-provisioning or a new trust root; a separately reviewed and approved design is required.
- If the local store is missing or damaged, it MAY be recovered from the verified offline copy.
- Reconciliation requires explicit human approval and MUST be recorded.
- Rollback of the authoritative store is detected by the generation chain in §7.8 and the independent custody register in §7.9; a writable local copy is not an anti-rollback reference.
- A writable local trust store does not independently protect against a same-user attacker.

### 7.7 Independent fingerprint acquisition

The controlled key-generation environment is a trusted console or separate machine that is independent of the application's runtime filesystem and network path.

1. The generation tool computes the fingerprint and displays it on the trusted console, or writes it to separately transferred media controlled by the operator.
2. The operator reads the fingerprint from the trusted console or media and compares it to the fingerprint presented by the application's enrollment interface. The comparison is performed by the operator; the application MUST NOT perform or certify the comparison.
3. The application MUST NOT be the sole source of the fingerprint it asks the operator to approve. If the trusted console or independent media is unavailable, enrollment MUST fail closed.
4. The enrollment record MUST include the operator identity, timestamp, the verified fingerprint and the acquisition channel, and MUST be stored in the protected local and offline trust stores.
5. Trust assumptions: the trusted console, the operator and the generation environment are trusted. This protocol does not protect against a fully compromised generation environment; it protects against the application or an attacker-controlled path supplying the fingerprint.

### 7.8 Offline trust-store authenticity and anti-rollback

The authoritative offline trust store MUST reside on write-once or hardware write-protected media. A writable or unverified copy MUST NOT be represented as independent rollback protection.

#### 7.8.1 Media and custody

- The authoritative medium MUST be write-once or hardware write-protected. The medium identifier MUST be recorded in the protected local store at provisioning and verified before use.
- Physical custody is controlled by a named operator role. Substitution or replacement of the medium requires a human-authorized re-provisioning procedure that records the new medium identifier.
- A writable copy is a convenience copy only; it MUST NOT be used as the authoritative anti-rollback reference.

#### 7.8.2 Generation chain

- Each trust-store generation is a canonical record containing `trust_store_generation`, `previous_trust_store_digest`, `signing_key_id`, the full enrolled-key set, rotation records, revocation state, and a signature by the key identified by `signing_key_id` (§4.9.1).
- Generations form a chain: `generation = previous generation + 1` and `previous_trust_store_digest` links to the previous generation.
- The genesis generation is provisioned in a controlled procedure; its digest is recorded in the protected local store and in the offline anchor.
- The verifier follows the chain from the genesis to the latest generation on the authoritative medium. A stale but internally consistent medium with a lower generation is rejected.
- Rotation and revocation are retained across generations because each generation carries the full enrolled-key and revocation state.

#### 7.8.3 Latest-generation establishment and rollback detection

- The latest generation is the highest valid generation reachable from the genesis on the authoritative write-once medium. The local store records the last verified generation as a cache only.
- Rollback is detected by comparing the presented generation chain against the genesis and the write-once medium, not against a second writable copy.
- If the latest-generation reference is missing, or the chain cannot be verified from the genesis, verification MUST fail closed.

#### 7.8.4 Replacement, loss and damage

- Replacement media is authorized by a human procedure; the new medium identifier is recorded and the old medium is retired.
- Lost, damaged or unavailable media: fail closed. Restore only from a separately retained trusted copy that independently verifies against the surviving custody reference and accepted predecessor head. If that reference or continuity cannot be established, do not claim restoration; re-provisioning or a new trust root requires a separately reviewed and approved design and must retain the prior evidence.
- A stale but internally consistent medium is rejected by the generation chain.
- If authenticity or latest-generation status cannot be established, verification fails closed.

#### 7.8.5 Assumptions and boundary

The write-once/hardware write-protected medium and its custodian are trusted. A same-user attacker who can physically substitute the authoritative medium is outside the protection boundary unless hardware write-protection and custody controls prevent it. A writable or unverified copy does not provide independent rollback protection.

### 7.9 Independent custody register for latest-generation freshness

The latest accepted trust-store generation MUST be established by an independent custody register together with a separately controlled physical custody reference, both outside the application's writable state. The register provides an auditable chain of acceptances; the physical reference terminates the trust chain. The protocol does not create an unbounded hierarchy of registers or references.

#### 7.9.1 Register identity and roles

- `register_id` identifies the register and is distinct from `medium_id`.
- Roles and separation:
  - **Custodian:** maintains the register and appends entries; never rewrites an entry.
  - **Independent custody officer:** maintains the physical custody reference; MUST NOT be the custodian and MUST NOT be the application operator.
  - **Authorizing officer:** authorizes genesis, replacement and transition; distinct from the custodian.
- The custody officer MUST NOT operate the application during recovery. An authorizer MUST NOT approve their own recovery or custody action or control the approval evidence they are attesting to.
- The application MUST NOT write the register or the physical reference. A register entry signed by the application or by a key under application control is invalid.
- The register is a write-once physical or separately controlled electronic record; entries are append-only.

#### 7.9.2 Genesis provisioning

- Genesis is authorized by the authorizing officer and recorded as the §4.9.14 `CUSTODY_GENESIS` entry.
- The genesis binds `register_id`, the first `medium_id`, `trust_store_generation = "1"`, `trust_store_digest`, `previous_register_digest = null`, and the authorizing officer identity.
- The genesis entry is written to the register and to the independent physical custody reference before any generation is accepted.
- A register without a valid genesis entry MUST NOT be used.

#### 7.9.3 Register entries

- Normal entries follow §4.9.15; replacements and medium changes follow §4.9.16.
- Entry integrity: `entry_signature` authenticates each entry to the custodian-role credential; `previous_register_digest` links entries; `register_sequence` increments by exactly one.
- The verifier recomputes every entry digest and signature from the register bytes and rejects a broken chain.

#### 7.9.4 Independent physical custody reference

- A physical record (paper register or separate hardware token) maintained by the independent custody officer, outside the application's writable state and outside the custodian's sole control.
- Each reference entry records the latest accepted `register_id`, `register_sequence`, `trust_store_generation`, `trust_store_digest`, and a link to the previous reference entry.
- The reference is updated only through the same authorized acceptance procedure that updates the register.
- The reference is the terminating anti-rollback anchor; no further independently protected copy exists beyond it.

#### 7.9.5 Operator verification procedure

Before accepting a medium, the operator MUST perform all of the following, reading the physical reference directly rather than through the application:

1. Read the physical custody reference and record `reference.register_id`, `reference.register_sequence`, `reference.trust_store_generation`, `reference.trust_store_digest`.
2. Read the presented register's latest entry and compare `register_id`, `register_sequence` and `trust_store_generation` with the reference.
3. Verify the presented register's chain from genesis (or from the last `REGISTER_TRANSITION`) using `previous_register_digest` and `entry_signature`.
4. Verify the presented medium's generation record against the register's latest `trust_store_digest` (§4.9.1).
5. Apply the freshness decision in §7.9.6.
6. Record the verification evidence: operator identity, timestamp, reference values, register values, medium identifier and digests.

If any step cannot be completed, verification fails closed.

#### 7.9.6 Freshness decision

- Presented register `register_id` differs from the reference `register_id`: reject (wrong or retired register).
- Presented register `register_sequence` is lower than the reference sequence: reject.
- Presented register latest `trust_store_generation` is below the reference latest: reject as stale.
- Equal: verify the register digest and the medium generation digest.
- Above: not yet accepted; reject until the reference is updated through the authorized procedure.
- Register unavailable, conflicting, duplicated, substituted or unverifiable: fail closed.

**Generation-9 versus generation-12.** If generation 12 was previously accepted, the reference records generation 12. A presented register whose latest entry is generation 9 has a lower `trust_store_generation` and a lower `register_sequence`; steps 2 and the freshness rule reject it even though that register is internally valid and write-once. Immutability proves the register was not rewritten; it does not prove freshness.

**Substitution of the register itself.** An older register is detected only because the independent reference retains the latest accepted head. If the reference is intact, the older register is rejected as above. If the reference is itself unavailable, damaged or suspected of substitution, §7.9.7 applies; the protocol does not claim protection against an attacker who can substitute the physical reference.

#### 7.9.7 Replacement, loss and conflict

- Replacement of a register or authoritative medium requires a §4.9.16 `REGISTER_TRANSITION` entry, authorized by the authorizing officer and recorded in the reference. The transition binds `predecessor_register_id` and `predecessor_register_head_digest`, so the prior accepted head is preserved and auditable.
- If the custodian or independent custody officer is unavailable, verification and state changes MUST stop. No application-controlled copy or unverified delegate may substitute for either role. A successor role holder may act only after an authorized replacement is recorded and independently verified.
- Lost, damaged, duplicated, substituted or conflicting register or reference: fail closed; human resolution; no silent resume.
- If the independent reference is unavailable or suspected of rollback: fail closed. This protocol does not authorize establishing a new trust epoch; any future new root requires a separately reviewed and approved design. A new trust epoch MUST NOT be represented as preserving the prior verified history.
- Recovery MUST NOT use another replaceable copy of the same register as its own authority.

#### 7.9.8 Residual trust assumptions

The terminating assumption is physical custody of the independent reference by the independent custody officer. The custodian, the authorizing officer, the write-once media and the physical reference are inside the security boundary. A compromise of the independent officer, collusion of the custodian and authorizing officer, or physical substitution of the reference is outside the boundary. A valid signature proves authenticity, not freshness; freshness is established by the independent reference. A writable or unverified copy is never the sole anti-rollback authority. The protocol explicitly does not claim anti-rollback protection against an attacker who can substitute the independent physical reference or defeat the specified physical custody procedure.

---

## 8. Trust-state journal and crash consistency

### 8.1 Journal records

Each journal record MUST be canonical JSON with:

```json
{
  "record_type": "SEQUENCE_ALLOCATION | PENDING_TRANSITION | SIGNING_STARTED | SIGNED_TRANSITION | COMMITTED_HEAD | ABORTED_TRANSITION | ABANDONED_ALLOCATION | RECOVERY_EPOCH | RECOVERY_RESERVATION | APPROVAL_ACCEPTED",
  "epoch_id": "<uuid>",
  "record_sequence": "<decimal string>",
  "operation_id": "<uuid>",
  "attempt_sequence": "<decimal string>",
  "checkpoint_sequence": "<decimal string>",
  "previous_record_digest": "<64-hex>",
  "payload": {},
  "record_checksum": "<64-hex>"
}
```

`record_checksum = SHA-256(canonical_json_bytes_without_checksum)`. Records MUST be framed with a `uint32_be` length prefix followed by the canonical JSON bytes. A `SEQUENCE_ALLOCATION` record carries the allocated `checkpoint_sequence`, `operation_id` and `attempt_sequence`; an `ABANDONED_ALLOCATION` record carries a durably allocated sequence that has no matching transition.

`RECOVERY_RESERVATION` is written to the durable recovery reservation ledger defined in §8.6.4, not to the working journal. It uses the same envelope; its payload is §4.9.13. `RECOVERY_EPOCH` is the first record of a recovery journal and its payload is §4.9.8.

### 8.2 Write ordering

The trusted-state authority MUST persist a checkpoint transition in this order:

1. Append and flush the allocation record (`SEQUENCE_ALLOCATION`).
2. Append and flush the pending record (`PENDING_TRANSITION`).
3. Append and flush `SIGNING_STARTED`; it consumes the operation's single signing attempt.
4. Invoke the signer once and append and flush `SIGNED_TRANSITION` containing the signature and its exact pending/checkpoint/key bindings.
5. Re-read and independently verify `SIGNED_TRANSITION`.
6. Append and flush `COMMITTED_HEAD`, referencing the verified signed-record digest.
7. Update the trusted-head cache by writing a temporary file, flushing, and atomically renaming over the canonical head file.

For recovery, the independently accepted approval and its receipt MUST be durably verifiable before `RECOVERY_RESERVATION` is created. The reservation MUST be signed by the previously active enrolled key and MUST bind the accepted approval. It MUST be appended and flushed before the recovery journal is created. The signed `RECOVERY_EPOCH` record MUST be appended and flushed as the first record of the new journal before any other record.

A checkpoint success MUST NOT be reported before the allocation record, committed record and head cache are durable. A recovery success MUST NOT be reported before approval acceptance, reservation and verified epoch are durable. `FlushFileBuffers`, rename and local checksums do not by themselves establish power-loss durability (§8.4).

### 8.3 Recovery rules

1. **Classification source.** Recovery MUST classify records using only: (a) the last verified durable committed state; (b) the expected next operation derived from that state; and (c) independently verified operation identity and sequence information (`operation_id`, `attempt_sequence`, `checkpoint_sequence`, `record_sequence`) that can be validated without trusting the damaged record's own `record_type`. A damaged record's own `record_type` MUST NOT be used to classify it.
2. **Allocation record.** The last durable `SEQUENCE_ALLOCATION` establishes `last_allocated_checkpoint_sequence`. A torn or checksum-failing trailing `SEQUENCE_ALLOCATION` is an uncertain allocation: the allocator MUST enter `ALLOCATOR_HALTED_RECOVERY_REQUIRED`, MUST NOT reuse the sequence, MUST NOT discard the damaged bytes, and MUST follow §8.6. A durable `SEQUENCE_ALLOCATION` with no matching pending or committed record is an abandoned allocation: the sequence is consumed and an `ABANDONED_ALLOCATION` record MUST be appended. An incomplete allocation record MUST NOT be silently discarded to permit reuse.
3. **Trailing incomplete or checksum-failing record.** An incomplete or checksum-failing trailing record MUST NOT be automatically classified as pending and MUST NOT be silently discarded. The trusted-state authority MUST establish the expected next operation from the last verified committed state and the durable allocation state. If the trailing bytes are consistent with that expected pending operation, the operation MAY be aborted and an `ABORTED_TRANSITION` record appended. If the trailing bytes are inconsistent with the expected operation, or the expected next operation cannot be established unambiguously, the system MUST fail closed, preserve the original journal and the damaged bytes, MUST NOT truncate, repair or discard evidence, and MUST require the defined recovery procedure with explicit human approval.
4. **Committed operation vs interrupted pending operation.** A committed operation is one whose `COMMITTED_HEAD` record is present, references one valid `SIGNED_TRANSITION`, and whose signature and chain link verify against the trusted head. An interrupted pending operation is any record after the last verified committed record that matches the expected next operation derived from the trusted head and the durable allocation. Records after the last verified committed record that do not match the expected next operation MUST fail closed.
5. **Corruption, gap or conflict in committed records:** fail closed; preserve evidence; require explicit human approval.
6. **Journal/head disagreement:** if the head cache is older than the journal's last committed record, reconstruct from the journal; if it is newer or conflicts, fail closed.
7. **Ambiguity:** if classification remains uncertain, fail closed, preserve evidence and stop. Damaged records MUST NOT be silently discarded, repaired or reinterpreted.
8. **Signing-start without durable signature:** the signing outcome is unknown. The signer MUST NOT be invoked again for that operation. Preserve the evidence and fail closed; the consumed sequence MUST NOT be reused. Continue only through a defined abort/recovery path.
9. **Crash after durable signature before commit:** verify the exact `SIGNED_TRANSITION` from durable bytes and commit only that bound checkpoint, or abort under the explicit rules. Do not sign again.
10. **Crash after commit before reporting:** a valid durable `COMMITTED_HEAD` is authoritative; a repeated exact request returns the committed state. Rebuild a stale head cache from the journal.
11. **Sequence reuse prohibition.** A sequence that was durably allocated is never reused. If the durability of an allocation cannot be established, the allocation is uncertain and the system MUST fail closed rather than reuse the sequence.

#### 8.3.1 Signing-transition crash-state matrix

`PENDING_TRANSITION` never contains a signature. A signature is proven durably recorded only by a valid `SIGNED_TRANSITION`; a transition is committed only by a valid `COMMITTED_HEAD` that references that signed record.

| Crash point | Durable evidence | Recovery decision |
|---|---|---|
| Before `SIGNING_STARTED` is durable | Allocation and possibly `PENDING_TRANSITION`; no signing attempt authorized | Do not infer signing occurred. Abort or resume only under the normal pre-signing rules; the allocated sequence remains consumed. |
| `SIGNING_STARTED` durable; signer not known to have completed | `SIGNING_STARTED`, no valid `SIGNED_TRANSITION` | Signing outcome is unknown. Do not execute the signing operation again. Do not commit or reuse the sequence; fail closed and preserve evidence. |
| Signature generated but not durably recorded | Same observable state as the preceding row | Treat as unknown; the in-memory signature is not evidence. Do not retry signing, commit, or reuse the sequence. |
| `SIGNED_TRANSITION` durable; no valid `COMMITTED_HEAD` | Exact signed record and signature, no commit record | Re-read and verify the signed record and checkpoint. Commit only that exact transition or abort under the explicit rules; never sign again. |
| `COMMITTED_HEAD` durable; head cache not yet updated | Commit record references a valid `SIGNED_TRANSITION` | The journal commit is authoritative. Rebuild the cache from the journal; do not create another transition. |
| Head cache updated; response not delivered | Valid `COMMITTED_HEAD` and corresponding signed record | Return the committed state for an exact idempotent retry. |
| Any durable write is torn or conflicts with prior state | Prior verified records plus preserved damaged bytes | Do not trust the damaged record or classify it from its own `record_type`. Apply §8.3; if the next state cannot be established unambiguously, fail closed. |

### 8.4 Persistence limitation

`FlushFileBuffers`, rename and filesystem caching do not by themselves establish power-loss durability. Power-loss and crash behaviour MUST be validated on the target Windows filesystems and storage configurations (§13, gate 6).

### 8.5 Duplicate records

- An exact duplicate record (same `record_sequence`, same `record_checksum` and same `previous_record_digest`) is idempotent and MAY be ignored.
- The same `record_sequence` with a different digest is a conflict and MUST fail closed.
- The same `operation_id` with a different payload digest is a conflict and MUST fail closed.
- Duplicates arising from interrupted retries are idempotent only when the records are exact duplicates; otherwise they MUST fail closed.

### 8.6 Uncertain allocation recovery

#### 8.6.1 Allocation states

| State | Meaning |
|---|---|
| `NO_ALLOCATION` | No allocation was attempted; the next sequence is available. |
| `ALLOCATION_DURABLE` | A `SEQUENCE_ALLOCATION` record was flushed; the sequence is consumed. |
| `ALLOCATION_UNCERTAIN` | A trailing `SEQUENCE_ALLOCATION` is torn or fails its checksum; durability is unknown. |
| `ALLOCATION_IDENTITY_INDETERMINATE` | The damaged record's sequence or operation identity cannot be read. |

#### 8.6.2 Detection without trusting damaged content

1. The last durable record establishes the expected next operation and sequence:
   - Durable `SEQUENCE_ALLOCATION` for sequence N: the expected next operation is `PENDING_TRANSITION` for sequence N.
   - Durable `PENDING_TRANSITION` for sequence N: the expected next operation is `COMMITTED_HEAD` or `ABORTED_TRANSITION` for sequence N.
   - Durable `COMMITTED_HEAD`, `ABORTED_TRANSITION` or `ABANDONED_ALLOCATION`: the expected next operation is `SEQUENCE_ALLOCATION` for `last_allocated_checkpoint_sequence + 1`.
2. Records after the last durable record are examined by position and checksum, never by their damaged `record_type`.
3. A trailing record that fails its length or checksum check is compared with the expected next operation using its readable `checkpoint_sequence` and `operation_id` fields.
4. If the expected next operation is `SEQUENCE_ALLOCATION`, the affected sequence is `last_allocated_checkpoint_sequence + 1`. If the readable fields agree, the state is `ALLOCATION_UNCERTAIN`; if they conflict or are unreadable, the state is `ALLOCATION_IDENTITY_INDETERMINATE`. The sequence is permanently reserved in both cases.
5. If the expected next operation is `PENDING_TRANSITION`, `COMMITTED_HEAD` or `ABORTED_TRANSITION`, the allocation is already durable and consumed. A torn trailing record is a torn transition, commit or abort for that allocation, not an uncertain allocation. The operation MAY be aborted, or the commit re-established from the durable state, under §8.3.
6. If the last durable state or the expected next operation cannot be established, fail closed.

#### 8.6.3 Allocator state and restrictions

On detecting `ALLOCATION_UNCERTAIN` or `ALLOCATION_IDENTITY_INDETERMINATE`, the allocator enters `ALLOCATOR_HALTED_RECOVERY_REQUIRED`. In this state:

- No new transition, allocation, commit or abort is permitted.
- The affected sequence is permanently reserved and MUST NOT be reused.
- The original journal and the damaged bytes MUST be preserved as evidence.
- The journal MUST NOT be truncated, repaired or rewritten.
- The journal MUST be quarantined under §8.6.4 and MUST NOT be appended to; recovery proceeds only through a new recovery epoch.

#### 8.6.4 Quarantine, reservation and recovery epoch

A damaged journal is permanently quarantined. Appending to it is prohibited. The recovery anchor itself is authenticated by the last previously trusted authority.

**Authorizing authorities.** Recovery requires BOTH (a) an independently authenticated human approval under this section and (b) cryptographic authorization by the enrolled key that was `ACTIVE` and signed the last verified checkpoint in the verified prefix (the *authorizing key*). Neither authority substitutes for the other. The key is identified from the independently verified enrolled-key set (§7.5, §7.7) and trusted head, never from damaged bytes. If the last verified checkpoint completed a rotation, the authorizing key is the new key; if the rotation is incomplete, it is the old key (§7.3). If the key is unavailable, compromised, revoked, or its signing result is uncertain, fail closed. Human approval MUST NOT substitute a new key or claim continuity.

**Approval and recovery ledgers.** The deployment-approved approval authority MUST maintain a rollback-resistant identity/authorization registry and one-time nonce state independently of the recovering application. It MUST atomically consume an approval nonce with acceptance and produce an independently verifiable receipt bound to the exact approval. The same receipt MUST be retrievable idempotently. An equivalent independently controlled physical register and freshness reference MAY be used only if they provide the same identity, scope, anti-replay, receipt and recovery properties. If no conforming authority is available, recovery MUST fail closed.

The local recovery reservation ledger is append-only protected state, separate from the working journal, quarantined journals and recovery journal. It stores quarantine evidence, `APPROVAL_ACCEPTED` evidence and reservations. Local records MUST be reconciled with the independent authority receipt; local checksums do not authenticate the approval or prevent rollback. Completed entries MUST NOT be rewritten. A torn or conflicting ledger tail is preserved and fails closed.

**Separation of duties.** The human recovery authorizer MUST NOT be the recovery operator or the controller of the signing operation for that recovery, and MUST NOT control the approval evidence being attested. The custodian and independent custody officer MUST remain separate; the custody officer MUST NOT operate the application during recovery. Deployment policy MUST name role holders and permitted combinations. It MUST prohibit self-approval without requiring five different people.

**Procedure.**

1. Acquire the durable operation lock (§6.4). Concurrent recovery processes are rejected.
2. Quarantine the damaged journal: preserve the original bytes without truncation, rewriting, repair or concealment; construct the §4.9.12 quarantine evidence and compute `quarantine_id`.
3. Append and durably verify the quarantine evidence. If it is torn, conflicting or unavailable, no approval or reservation may be accepted; preserve the evidence and fail closed.
4. Establish the verified prefix, predecessor head, recovery level and authorizing key from independently verified state, never from damaged bytes. If any cannot be established, fail closed.
5. Prepare a non-authoritative proposal with a unique approval ID, nonce, reservation ID and epoch ID. Proposal preparation, nonce issuance and quarantining MUST NOT create a reservation, authorize recovery or change the trusted head. The approval authority MUST retain the issued challenge and nonce state.
6. Obtain the human approval artifact for exactly the proposed action and scope. Preserve the artifact and authentication evidence. Independently verify the identity/authorization registry state, human authenticator, role, authentication over the canonical artifact, expiry, revocation status, quarantine, predecessor, reservation, epoch, level and scope. A checksum, identity string, digest, write protection or Trust Anchor system-key signature alone MUST NOT be treated as human approval.
7. The approval authority atomically accepts the verified artifact and consumes its nonce, then returns a verifiable receipt (§4.9.21). It MUST retain the receipt and return the same receipt for an idempotent retry. If acceptance is ambiguous, no reservation may be created; reconcile with the authority or fail closed. A consumed nonce MUST NOT be reused.
8. Append and flush `APPROVAL_ACCEPTED`, preserving the artifact, authentication evidence, verification evidence and exact authority receipt. Re-read and independently verify the record and receipt. If the write is torn or the ledger conflicts with the authority, preserve the bytes and fail closed; retrieve and reconcile the same receipt. A new approval requires a new approval ID and nonce.
9. Only after step 8, create and append the signed §4.9.13 `RECOVERY_RESERVATION`. It MUST bind the accepted approval ID/digest/receipt, quarantine ID, predecessor head, exact reservation and epoch IDs, level and scope. The previously active enrolled key MUST sign it. `reservation_expires_utc` MUST be no later than the approval expiry. A crash before this record is durable permits resumption only for the same unexpired approved reservation and scope.
10. Create the new recovery journal and append and flush its first record: the signed §4.9.8 `RECOVERY_EPOCH`, using the same previously active enrolled key and referencing the exact reservation and accepted approval.
11. Re-read and verify the epoch: strict schema, signature, chain linkage, quarantine, predecessor, key, reservation, approval and receipt bindings. The fully verified durable `RECOVERY_EPOCH` is the recovery commit point and makes its reservation `RESERVATION_CONSUMED`. An unverified or torn epoch is not authoritative.
12. Retire the old sequence namespace permanently. Old sequences, checkpoints and keys MUST NOT be reused. Record reserved sequences when known; otherwise infer none and start the new `epoch_id`-scoped namespace at 0.
13. If an unconsumed reservation is torn, expired or unusable, a superseding reservation requires a new human approval, approval ID and nonce bound to the same quarantine and exact superseding reservation. A consumed reservation MUST NOT be superseded for the same quarantine.
14. If the previously active key is unavailable, compromised, revoked or has an uncertain signing outcome, fail closed. Do not substitute another key or represent a new trust epoch as continuity. This protocol does not authorize reinitialization; a future new trust root requires a separately reviewed and approved design, preserves all prior evidence and records the continuity break.

**One-quarantine-to-one-epoch.** Uniqueness is enforced by both the rollback-resistant approval/nonce authority and the recovery reservation ledger, not by a signature or digest alone. A `RECOVERY_EPOCH` is accepted only when its `reservation_id` resolves to one verified accepted-approval record and one reservation whose quarantine, predecessor, epoch, level, approval and key bindings all match, and whose human receipt, `reservation_signature` and `recovery_signature` verify. A second accepted epoch for the same `quarantine_id` is rejected. A new quarantine of a damaged recovery journal is a new recovery action and requires a new approval and nonce.

**Authentication under ordinary journal damage.** The recovery signature verifies against an enrolled public key acquired independently of the journal (§7.5, §7.7) and against canonical fields whose chain linkage is checked from the last verified head. Damage to the working journal therefore does not invalidate recovery-epoch authentication; it removes the ability to extend the damaged namespace, which is exactly why a new epoch is required.

**Cross-epoch ordering.** Checkpoints are ordered by the recovery-epoch chain, not by raw `checkpoint_sequence` across epochs. Sequence numbers are scoped by `epoch_id` and MUST NOT be compared across epochs. A checkpoint is newer than the trusted head if it is in the trusted head's epoch with `checkpoint_sequence > trusted_head.checkpoint_sequence`, or if it is in a recovery epoch that extends the trusted head's epoch through a verified `RECOVERY_EPOCH` chain. The verifier MUST apply this rule.

#### 8.6.5 Recovery crash matrix and authoritative evidence

At every point, a torn or unverified record is never authoritative. The approval authority receipt is the authority for human approval and nonce consumption; the signed reservation is the authority for the reserved transition; the first fully verified `RECOVERY_EPOCH` is the recovery commit point.

| Crash / damage point | Authoritative evidence | Restart action |
|---|---|---|
| Before quarantine or proposal | Last verified committed head | Preserve/quarantine evidence; no approval or reservation exists. |
| Proposal/challenge issued | Approval-authority challenge marked outstanding; prior head remains trust head | Proposal is non-authoritative. Resume only the identical challenge before expiry, otherwise expire it and issue a new nonce. |
| Artifact received or authentication verification interrupted | Preserved artifact, if any; prior head remains trust head | Reverify from the trusted registry and exact artifact; do not create a reservation. |
| Authentication verified, nonce not consumed | No accepted approval; prior head remains trust head | Repeat verification; acceptance is not inferred from transient verifier state. |
| Nonce-consumption call or receipt result ambiguous | Authority’s retrievable terminal receipt, if present; otherwise prior head | Query/reconcile with the authority. Never reuse the nonce. If state cannot be established, fail closed with no reservation. |
| Authority accepted; local `APPROVAL_ACCEPTED` absent | Independent authority receipt | Retrieve the same receipt and persist it. No reservation before local evidence is durably verified. |
| `APPROVAL_ACCEPTED` append torn or conflicting | Authority receipt plus preserved torn local bytes | Reconcile exact approval, nonce and scope. No reservation until exact state is established; otherwise fail closed. |
| Accepted approval durable, no reservation | Verified artifact, receipt and `APPROVAL_ACCEPTED` record | Resume only the same unexpired reservation ID, epoch ID and scope. |
| Approval expired before reservation | Expired accepted evidence; nonce remains consumed | No reservation. Preserve evidence; obtain new approval ID and nonce. |
| Reservation signing result uncertain | Accepted approval and signer’s retrievable exact operation result, if available | Retrieve exact result only. Otherwise no reservation is accepted, no new signing attempt is made, and recovery fails closed. |
| Reservation append torn | Accepted approval and preserved torn reservation bytes | Never reuse the reservation ID. Require new approval ID/nonce for a superseding reservation; preserve and link the old attempt. |
| Reservation durable, epoch absent | Verified acceptance receipt and signed reservation | Resume only that exact unexpired reservation and epoch. |
| Reservation expired before epoch commit | Expired reservation and prior accepted evidence | Do not resume. Obtain a new approval ID/nonce and create an explicitly superseding reservation; preserve the expired record. |
| Epoch write torn | Reservation, approval evidence and torn epoch bytes | Epoch is not authoritative. Quarantine the recovery journal; a successor epoch requires a new approval and nonce bound to its new quarantine. |
| Epoch flushed, verification incomplete | Reservation, receipt and epoch bytes | Reverify from durable bytes; accept only if every signature and binding validates. Otherwise preserve and fail closed. |
| Epoch fully verified | Exact reservation, receipt and verified `RECOVERY_EPOCH` | The epoch is committed; resume only its new namespace. |
| Two recovery processes | Durable lock and approval/reservation authorities | Serialize; reject the competing process. |
| Authority registry/receipt or ledger lost, rolled back or unavailable | Last independently verified trusted head | Fail closed. Never reconstruct approval from local digest or checksum; any future new trust root requires a separately reviewed and approved design. |
| Previously active key unavailable, revoked, compromised or uncertain | Last verified predecessor; no valid recovery signature | No recovery epoch. Do not substitute a key or claim continuity. |

#### 8.6.6 Multiple and indeterminate damage

- One damaged trailing record: quarantine; establish the verified prefix; create a recovery epoch.
- Multiple damaged trailing records: the verified prefix ends before the first damaged record. The number of attempted allocations is unknown; no sequence is inferred; the old namespace is retired and a new epoch is created.
- A damaged allocation followed by a damaged transition: the same treatment; the uncertainty covers all records after the verified prefix.
- A damaged record after an already uncertain allocation: the journal is already quarantined; no further inference.
- A damaged recovery record: quarantine the recovery journal (producing a new `quarantine_id`) and create a new epoch at `recovery_epoch_level + 1` through the §8.6.4 reservation procedure; `recovery_epoch_level` is bounded (maximum 3). Any subsequent damage requires permanent halt; human approval cannot override the bound.
- Corruption inside the previously verified prefix: fail closed; the prefix is not trustworthy. This protocol does not authorize a new trust root; preserve evidence and require a separately reviewed and approved design.

#### 8.6.7 Recovery-level scope and limit

**Meaning and scope.** `recovery_epoch_level` is a property of the installation's trust state, not of an individual journal or epoch. It counts how many successor recovery epochs have been required because a working or recovery journal became damaged and could not be resumed.

**Increment.** The level increases by exactly one each time a recovery epoch is created for a damaged working or recovery journal at level L, producing a successor at level L+1. It does NOT increase when the same damage is re-quarantined, when a durable reservation is resumed, when an epoch is resumed without new damage, or when human approval is repeated. The incremented level is durably anchored twice: in the signed §4.9.13 reservation and in the signed §4.9.8 `RECOVERY_EPOCH`.

**Authoritative value.** The level is authoritative only when carried by a reservation and an epoch record whose signatures verify against the authorizing key. An unsigned, unkeyed or unverified claim of a lower level MUST be ignored. Verification MUST use the highest validly authenticated level reachable from the trusted head along the recovery chain.

**Bound.** The maximum level is 3. Any attempt to create a fourth recovery epoch MUST fail closed and enter `ALLOCATOR_HALTED_PERMANENT`. Human approval, key availability or local state MUST NOT override this limit. Reaching the bound is a deliberate fail-closed availability limitation, not evidence that integrity failed.

**New trust epoch.** Establishing a new trust root is distinct from a recovery epoch that extends an existing verified prefix. Key generation, enrollment and genesis require separate human approvals; an approval for recovery MUST NOT be reused. This protocol defines no new-trust-genesis record or procedure and does not authorize activation of a new root. If the previous key is unavailable, compromised or revoked, no recovery epoch may be used to imply continuity. A future new-trust-epoch mechanism requires a separately reviewed and approved design that records the continuity break and preserves all prior evidence.

**Evidence retention.** All prior recovery evidence MUST remain retained and auditable. A future, separately approved trust-genesis design MUST NOT delete, truncate, rewrite or supersede quarantined journals, quarantine-evidence records, reservation-ledger entries or prior `RECOVERY_EPOCH` records. The `prior_recovery_chain_digest` field binds the ordered history so erasure is detectable.

---

## 9. Offline trust-anchor procedure

### 9.1 Required approval order

The operator MUST perform these stages in order. Stages MUST NOT be reordered or collapsed:

1. **Prepare export.**
2. **Copy to offline media.**
3. **Verify the copied journal chain and public-key fingerprints.**
4. **Compare against the previous approved offline head.**
5. **Operator approves the exact head digest.**
6. **Record the new offline anchor as committed.**

### 9.2 Export contents

The export MUST include the full checkpoint chain (genesis to head), the trusted latest-checkpoint record, the public-key identity records, the database/installation identity record, and an export manifest with per-file digests.

### 9.3 Operator verification

The operator MUST independently verify: every checkpoint signature with the enrolled public key; every chain link; generation/sequence progression; database and installation identity; and that the proposed head is a descendant of the previous approved offline head.

The operator CANNOT independently verify backup-content genuineness or that the local signer and coordinator were not compromised.

### 9.4 Media independence and conflict handling

Write-protected or write-once offline media MUST be used for the independent offline-trust claim. If writable media is used, the offline comparison provides availability and stale-anchor detection only and MUST NOT be described as rollback resistance or independent trust. If the offline media is compromised or rewritten, a coordinated local rollback cannot be detected; the incident MUST be escalated and the anchor re-established from a trusted copy or by explicit human approval.

If the local head is newer than the offline anchor, update the offline anchor. If the offline anchor is newer than local state, treat it as suspected local rollback and require explicit human approval. If both contain different valid heads, classify `FORK`; neither is authoritative; require human resolution. A self-consistent chain signed by an unenrolled replacement key MUST NOT be accepted.

### 9.5 Missing anchors and interrupted approval

- **Missing previous offline anchor.** If the previous approved offline head is missing, the system MUST fail closed; a new anchor MUST NOT be established without explicit human approval, and the absence MUST be recorded.
- **Lost or damaged offline media.** The system MUST fail closed and MUST NOT establish a new anchor from an untrusted copy without explicit human approval.
- **First-time anchor establishment.** The operator MUST approve the exact head digest and the database/installation identity, and the approval MUST be recorded as the first anchor.
- **Crash after approval before durable commitment.** The approval MUST be treated as not committed. The approval MUST bind to the exact checkpoint-head digest and the relevant identity and counter values. A repeated request for the same digest MUST be idempotent and return the committed anchor; a conflicting approval MUST fail closed.
- **Repeated approval of the same digest.** Idempotent; return the committed anchor.
- **Replayed approval requests.** Rejected by the authorization nonce binding.
- **Conflicting approval records.** Fail closed; require human resolution.
- An export that fails verification MUST NOT be marked complete. The previous known-good offline copy MUST be retained until a new copy verifies.

### 9.6 Offline anchor commitment and verification

An offline anchor becomes committed only when BOTH:

1. an `OFFLINE_APPROVAL` record (§4.7) binding the exact proposed head is durably recorded, and
2. an `OFFLINE_ANCHOR` record (§4.6) for that head is durably written to write-protected or write-once media.

An operator's approval alone MUST NOT be treated as a committed anchor.

The approval MUST bind `checkpoint_head_digest`, `checkpoint_sequence`, `database_id`, `installation_id`, `key_id` and `previous_anchor_digest`. A changed head, identity, counter or a conflicting approval MUST invalidate the approval.

Verification procedure:

1. Recompute `approval_checksum` and `anchor_checksum`.
2. Verify the approval binds the exact head and trust context.
3. Verify the anchor's `checkpoint_head_digest` against the locally verified chain.
4. Verify `previous_anchor_digest` links to the previously committed anchor.
5. Verify the anchor resides on write-protected or write-once media.

Duplicate and replay handling: a repeated approval with the same `approval_id` and identical binding is idempotent; a replayed approval for an older head is `STALE` and rejected; a conflicting approval fails closed.

#### 9.6.1 Approval trust model

The approval checksum detects accidental corruption only and is not authentication. Human approval MUST be authenticated by a deployment-approved method that meets §8.6.4's independent identity, exact-content binding, role, expiry, revocation and replay requirements. The same requirements apply to offline-anchor approvals; a recovery approval MUST NOT be reused for an offline anchor.

- The trusted offline approval environment is a trusted console or air-gapped machine independent of the application's runtime filesystem and network path.
- The operator independently views the exact proposal: `checkpoint_head_digest`, `checkpoint_sequence`, `database_id`, `installation_id`, `key_id` and `previous_anchor_digest`.
- The operator approves that exact proposal. The approval binds to those values; any change invalidates it.
- The approval authority authenticates the registered human and consumes the nonce for the exact canonical approval, then issues an independently verifiable, idempotently retrievable receipt.
- The offline approval media is write-once or hardware write-protected. Write protection and physical custody help preserve evidence; they do not prove who approved it.
- The verifier checks the human-authentication evidence, registry/role/validity/revocation state, authority receipt, exact proposal binding, nonce-consumption state, medium identifier and write-protection state.
- Evidence retained: the canonical approval, authentication evidence, authority receipt, registry version, operator identity, timestamp, medium identifier and proposal binding.
- Limitations: this model does not protect against a compromised approval environment or a custodian attack. A checksum MUST NOT be described as authentication.

#### 9.6.2 Approval nonce lifecycle

- The offline-anchor `approval_nonce` is 128 bits (16 bytes), hex-encoded, generated by the Windows CNG system-preferred RNG call `BCryptGenRandom(NULL, pbBuffer, 16, BCRYPT_USE_SYSTEM_PREFERRED_RNG)`, where the first argument is the null provider handle, `pbBuffer` is the 16-byte output buffer, `16` is the output length in bytes, and `BCRYPT_USE_SYSTEM_PREFERRED_RNG` is the required flag. `BCRYPT_RNG_ALGORITHM` is an algorithm identifier used only with `BCryptOpenAlgorithmProvider`; it MUST NOT be passed as the `hAlgorithm` handle in this call form. Any non-success NTSTATUS fails closed and no nonce is issued. The output buffer MUST be held only in memory long enough to hex-encode and submit the nonce to the approval authority, and MUST be zeroized after use. Another source is permitted only under an explicit implementation compatibility gate.
- Uniqueness scope is per installation and trust context.
- The nonce is generated by the offline approval environment when the proposal is created.
- The approval authority atomically consumes it when accepting the authenticated approval and issuing the receipt; the nonce MUST NOT be reused even if local persistence later fails.
- Outstanding nonce values are recorded in the approval record; used nonces are retained.
- Replay and duplicate requests are rejected: a repeated request with the same `approval_id` and identical binding is idempotent; a request reusing a used nonce with a different binding is rejected.
- A crash with an ambiguous authority result requires receipt reconciliation. If consumption cannot be established, fail closed and never reuse the nonce; a new request requires a new nonce.
- The verifier MUST reject nonce reuse within the defined trust context.

---

## 10. Inventory verification and status dimensions

The inventory verifier MUST report separate dimensions, not one overloaded status:

| Dimension | Meaning |
|---|---|
| `CONTENT_VERIFIED` | Artifact digest matches the manifest |
| `PAIR_CONSISTENT` | Manifest structurally valid and belongs to the pair |
| `SIGNATURE_VALID` | Checkpoint signature verifies |
| `DATABASE_ID_MATCHED` | Manifest/checkpoint database identity matches the trusted head |
| `CHAIN_VALID` | `previous_checkpoint_digest` links to the trusted head |
| `CURRENT` | `checkpoint_sequence` equals the trusted head |
| `STALE` | `checkpoint_sequence` below the trusted head |
| `CONFLICT` | Same sequence, different digest |
| `RECOVERY_CHAIN_VALID` | The candidate epoch's `RECOVERY_EPOCH` signature verifies and its reservation binds exactly one quarantine (§8.6.4) |
| `UNAUTHENTICATED` | No valid signature or anchor |
| `TRUST_ANCHOR_UNAVAILABLE` | Trusted head missing, corrupt or inaccessible |

`checkpoint_sequence` gaps caused by aborted allocations are valid history. The verifier MUST NOT require contiguity. Within one `epoch_id`, it MUST verify `candidate.checkpoint_sequence > trusted_head.checkpoint_sequence`; across epochs it MUST apply the recovery-epoch ordering defined in §8.6.4 and MUST verify the signed `RECOVERY_EPOCH` chain and its reservation binding. It MUST verify the digest-chain link and the trusted head equality for `CURRENT`. A checkpoint in an epoch whose recovery signature or reservation cannot be verified MUST be reported `UNAUTHENTICATED`, not merely stale.

The inventory MUST NOT report an authenticated status without `SIGNATURE_VALID`, `DATABASE_ID_MATCHED`, `CHAIN_VALID`, `RECOVERY_CHAIN_VALID` (for any epoch beyond the genesis) and `CURRENT`. The inventory MUST NOT update the trusted head or the offline anchor.

---

## 11. Event-chain binding

The backup checkpoint chain is separate from the event journal chain. A checkpoint MUST record `event_binding`. Until the `TECHNICAL_SPEC.md` §12.3 event hash chain is implemented and independently verified, `event_binding` MUST be the literal string `UNBOUND`.

`null` MUST NOT be used and MUST NOT be interpreted as an empty or verified event chain. Backup checkpoint signing MUST NOT be represented as proving the authenticity of unbound event contents.

When the event chain exists, the checkpoint MUST bind `event_stream_id`, `event_sequence` and `event_chain_head`, and the verifier MUST compare them with the trusted event head.

---

## 12. Threat model and security limitations

### 12.1 Properties

| Property | Mechanism |
|---|---|
| Hash-chain integrity | Unkeyed SHA-256 and previous-record digests detect corruption and inconsistency |
| Digital-signature authenticity | ECDSA P-256 over the canonical checkpoint, recovery epoch and recovery reservation |
| Recovery uniqueness | A durable reservation ledger enforces one quarantine to one accepted epoch (§8.6.4) |
| Independent offline trust | Operator-approved offline anchor compared against the local head |
| Latest-generation freshness | Independent custody register plus a separately controlled physical custody reference (§7.9) |
| Local rollback detection | Generation/sequence and offline-head comparison |

### 12.2 Limitations

- Unkeyed SHA-256 hashes and previous-record digests do NOT authenticate a journal against an attacker able to rewrite them.
- A valid signature does NOT establish that event contents are truthful or that timestamps are independently trustworthy. A recovery signature authenticates the transition; it does not make damaged records verified history.
- Offline retention detects local rollback relative to the last operator-approved offline head. It does NOT independently establish backup-content genuineness and does NOT protect against a compromised local signing authority.
- Same-user malware MAY invoke the signer or modify local state, including the recovery reservation ledger. Administrators and full OS compromise are outside local protection guarantees. Loss or manipulation of the reservation ledger fails closed and may require a separately approved new-trust design.
- The custody-register anti-rollback guarantee terminates at the independent physical custody reference. Substitution of that reference, or compromise of the independent custody officer, is outside the boundary.
- If the database and all local checkpoint files are manipulable together, a local verifier cannot prove which checkpoint is newest.
- `recovery_epoch_level` exhaustion is a deliberate fail-closed availability limit, not an integrity failure; a hostile actor who can repeatedly damage journals can force permanent halt.

Threats requiring an independent external witness or hardware-backed authorization are outside this protocol's protection boundary.

---

## 13. Implementation acceptance gates

The following MUST pass before implementation approval. Unverified properties MUST be labelled unverified.

1. **CNG signature interoperability and encoding test vectors** (§5.5, §5.6).
2. **Public-key enrollment, fingerprint, independent acquisition and rejection-of-unenrolled-key test vectors** (§5.6, §7.5, §7.7).
3. **JCS canonicalization, strict-schema and field-level-schema validation test vectors** (§4.8, §4.9, §5.2, §5.2.1).
4. **Sequence allocation, pending-signature recovery and no-resign behavior, damaged-journal quarantine, action-bound human approval and nonce replay prevention, recovery-reservation ordering, one-quarantine-to-one-epoch, signed recovery-epoch, uncertain-allocation recovery, lock-recovery and crash-recovery tests** (§3, §6, §6.4, §8, §8.6, §8.6.7).
5. **Journal corruption, torn-record, multiple-damaged-record, duplicate-record, abandoned-allocation approval, torn-reservation, competing-recovery-epoch and ledger-loss tests** (§8.3, §8.5, §8.6.5, §8.6.6).
6. **Power-loss and persistence validation** on supported Windows filesystems and storage configurations (§8.4).
7. **Offline export, verification, missing-anchor, interrupted-approval, approval-authentication and nonce-replay workflow tests** (§9, §9.6.1, §9.6.2).
8. **Offline trust-store authenticity, generation-chain, custody-register genesis/entry/transition, independent physical custody reference, latest-generation anti-rollback, register-substitution and restoration-from-independent-trusted-copy tests** (§7.8, §7.9, §4.9.14–§4.9.16).
9. **Key rotation (including rotation-id uniqueness, rotation durability and revocation during an incomplete rotation), revocation, key-loss and enrollment-recovery tests** (§7.3, §7.5).
10. **Recovery-level increment and bound tests**, including rejection of any fourth epoch or reset under this protocol and preservation of all prior evidence (§8.6.7). A future reset requires a separate approved design and acceptance gates.
11. **CNG nonce generation contract tests** for `BCryptGenRandom(NULL, pbBuffer, 16, BCRYPT_USE_SYSTEM_PREFERRED_RNG)`, NTSTATUS failure fail-closed behaviour and buffer zeroization (§9.6.2).
12. **Threat-model regression tests** (§12).

---

## 14. References

- `CONSTITUTION.md` §9.1 — ORIGIN Security Standard.
- `TECHNICAL_SPEC.md` §12 — ORIGIN TRADER security architecture; §12.3 event hash chain; §12.4 Windows key and credential protection; §12.9 Backup Trust-Anchor Protocol.
- `README.md` — implementation status.

**ORIGIN TRADER**

*Intelligence with boundaries. Autonomy with accountability. Continuous evolution through evidence.*
