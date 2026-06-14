# Example — PostgreSQL slow query: Seq Scan on big users table + Sort spill

> Illustrative walkthrough. Schema, row counts, plan numbers, and timings
> are fabricated for teaching. Always re-run `EXPLAIN (ANALYZE, BUFFERS)`
> on your real prod-sized data before declaring victory.

## The user's prompt

> "This query times out at 30 s in our reporting endpoint. Postgres 15.
> `users` has ~50M rows, `orders` has ~200M. We have a primary key on
> `users(id)` and `orders(id)`, that's it."

```sql
SELECT u.id, u.email, COUNT(o.id) AS order_count
FROM users u
LEFT JOIN orders o ON o.user_id = u.id
WHERE u.country = 'IN'
  AND u.created_at > now() - interval '30 days'
GROUP BY u.id, u.email
ORDER BY u.created_at DESC
LIMIT 50;
```

`EXPLAIN (ANALYZE, BUFFERS)` output (illustrative):

```
Limit  (cost=…)  (actual time=27310.4..27310.7 rows=50 loops=1)
  Buffers: shared hit=…  read=…
  ->  Sort  (cost=…)  (actual time=27310.4..27310.6 rows=50 loops=1)
        Sort Key: u.created_at DESC
        Sort Method: external merge  Disk: 8424kB
        ->  HashAggregate  (cost=…)  (actual time=22950.1..26980.3
                                       rows=748,201 loops=1)
              Group Key: u.id, u.email
              ->  Hash Right Join  (cost=…)  (actual time=18102.4..22441.7
                                              rows=4,820,113 loops=1)
                    Hash Cond: (o.user_id = u.id)
                    ->  Seq Scan on orders o  (cost=…)
                          (actual time=0.014..7820.9
                           rows=200,000,000 loops=1)
                    ->  Hash  (cost=…)  (actual time=18099.8..18099.8
                                          rows=748,201 loops=1)
                          Buckets: 65536  Batches: 16  Memory Usage: 4096kB
                          ->  Seq Scan on users u  (cost=…)
                                (actual time=0.012..17680.3
                                 rows=748,201 loops=1)
                                Filter: ((country = 'IN'::text)
                                  AND (created_at > (now() - '30 days'::interval)))
                                Rows Removed by Filter: 49,251,799
Planning Time: 0.42 ms
Execution Time: 27314.8 ms
```

---

## Step 1 — Intake

- **Engine:** PostgreSQL 15.
- **Tables:** `users` ~ 50M rows, `orders` ~ 200M rows.
- **Existing indexes:** PK on `users(id)`, PK on `orders(id)` — nothing
  else.
- **Selectivity of the user filter:** `country='IN' AND created_at >
  now() - '30 days'` returns ~748k rows ≈ **1.5%** of `users`.
- **Target:** sub-100 ms for a reporting endpoint.

## Step 2 — Capture the plan

Done — see above. The execution time is **27.3 s**.

## Step 3 — Diagnose the worst node(s)

| Node | Actual rows | Actual time (ms) | Loops | Flag |
|---|---|---|---|---|
| Seq Scan on `users` | 748,201 | 17,680 | 1 | 🚩 over-fetch — `Rows Removed by Filter: 49,251,799` |
| Seq Scan on `orders` | 200,000,000 | 7,821 | 1 | 🚩 full table scan, 200M rows |
| Hash (build side) | 748,201 | 18,100 | 1 | 🚩 `Batches: 16` (memory spill) |
| HashAggregate | 748,201 | 26,980 | 1 | ℹ️ |
| Sort | 50 | 27,310 | 1 | 🚩 `external merge Disk: 8,424 kB` |

Three problems, ordered worst-first:

1. **Seq Scan on `users`** filters 50M rows to 748k with a **selective
   1.5% predicate** — there is no index on `(country, created_at)`. The
   planner has to read the whole table.
2. **Seq Scan on `orders`** reads the entire 200M-row table because there
   is no index on `orders(user_id)`. The hash join builds on the smaller
   side (users) — fine — but the probe side has to be read in full.
3. **Sort spills to disk** (`external merge Disk: 8.4 MB`) because
   `work_mem` is at the 4 MB default; the same applies to the Hash build
   (`Batches: 16` = the hash table didn't fit and was partitioned).

## Step 4 — Hypothesize the fix

- A composite index `users (country, created_at DESC)` converts the Seq
  Scan into an Index Scan that returns ~748k pre-filtered rows directly,
  in the right order — the final Sort goes away (or becomes tiny).
- An index `orders (user_id) INCLUDE (id)` lets the planner pick a
  Nested Loop with index lookup against the ~748k users — far cheaper
  than scanning 200M rows.
- Raising `work_mem` to 64 MB lets the hash table and sort stay in
  memory (no `Batches: 16`, no `Disk:` spill).

We'll apply all three but introduce them **one at a time** and
re-EXPLAIN between.

## Step 5 — The Fix Plan

### 🟠 Verdict: **High wins available**

> Verdict because all three bottlenecks are well-understood — two missing
> indexes and an undersized `work_mem` — with no architectural changes
> required. Expect a 100×+ latency drop.

### Fix plan — ordered

```sql
-- 1. The big win: predicate index on users matching the WHERE + ORDER BY.
--    'country' first (equality), 'created_at DESC' second (range + sort).
--    CONCURRENTLY = online build, no AccessExclusiveLock on users.
CREATE INDEX CONCURRENTLY idx_users_country_created_at
  ON users (country, created_at DESC);

-- 2. The join-side index. INCLUDE(id) lets the join use an Index-Only Scan
--    when the planner only needs the id for the COUNT.
CREATE INDEX CONCURRENTLY idx_orders_user_id
  ON orders (user_id) INCLUDE (id);

-- 3. Refresh stats so the planner sees the new selectivity.
ANALYZE users;
ANALYZE orders;

-- 4. Keep the sort + hash in RAM (session-scoped; or set per-role globally
--    once you've measured your concurrent-query memory budget).
SET work_mem = '64MB';
```

Expected post-fix plan:

```
Limit
  ->  Sort   (in memory)
        ->  HashAggregate  (no spill)
              ->  Nested Loop
                    ->  Index Scan using idx_users_country_created_at on users
                          Index Cond: (country = 'IN' AND
                                       created_at > now() - '30 days')
                    ->  Index Only Scan using idx_orders_user_id on orders
                          Index Cond: (user_id = u.id)
```

Target: **< 50 ms** on a warm cache.

### Re-measure protocol

```sql
-- Warm-up
SELECT u.id, u.email, COUNT(o.id) AS order_count
FROM users u LEFT JOIN orders o ON o.user_id = u.id
WHERE u.country = 'IN'
  AND u.created_at > now() - interval '30 days'
GROUP BY u.id, u.email
ORDER BY u.created_at DESC LIMIT 50;

-- Hot run
EXPLAIN (ANALYZE, BUFFERS)
SELECT u.id, u.email, COUNT(o.id) AS order_count
FROM users u LEFT JOIN orders o ON o.user_id = u.id
WHERE u.country = 'IN'
  AND u.created_at > now() - interval '30 days'
GROUP BY u.id, u.email
ORDER BY u.created_at DESC LIMIT 50;
```

For cold cache: restart Postgres or `sudo sysctl -w vm.drop_caches=3` on
the host, then re-run `EXPLAIN (ANALYZE, BUFFERS)`. The cold run shows
the disk-read floor.

### Risk notes

- `CREATE INDEX CONCURRENTLY` takes ~2× the build time of a normal
  `CREATE INDEX` and can fail (leaving `pg_index.indisvalid = false`) if
  it deadlocks against long transactions. Check with:
  ```sql
  SELECT indexrelid::regclass, indisvalid FROM pg_index
  WHERE indisvalid = false;
  ```
  If invalid, `DROP INDEX CONCURRENTLY <name>;` and rebuild.
- `orders` is presumably write-hot. Adding a second index on `user_id`
  costs one extra B-tree page update per insert. Measure write p99 before
  and after.
- `work_mem` is **per Sort/Hash node, per parallel worker**. With 50
  concurrent connections each running a 4-node query, `work_mem = 64MB`
  could reserve up to ~12.5 GB. Size it against the connection pool, not
  RAM alone — or set it only for the reporting role.
- `country` is highly skewed (`'US'`, `'CN'`, `'IN'` are huge buckets;
  others are tiny). Watch for **parameter sniffing** — a plan made for
  `'US'` (40% of rows) may pick Seq Scan again because the index isn't
  selective enough for that value. If you see plan instability, consider
  `ALTER TABLE users ALTER COLUMN country SET STATISTICS 1000; ANALYZE
  users;` so the planner has a richer histogram.

---

> I cannot run this query against your live database. The numbers above
> are illustrative; re-run `EXPLAIN (ANALYZE, BUFFERS)` on prod-sized
> data, on both hot and cold caches, before declaring victory.
> ⚠️ Never `EXPLAIN ANALYZE` an `INSERT` / `UPDATE` / `DELETE` against
> production without wrapping in `BEGIN; ... ROLLBACK;` — it performs the
> write. Index changes slow writes; verify the win.
