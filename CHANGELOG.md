# Changelog

All notable changes to this project are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.0.0] - 2026-06-14

### Added
- Initial release of the **sql-optimizer** Agent Skill.
- `skill.md` methodology with the senior-DBA **6-step workflow**:
  reproduce on real data → capture `EXPLAIN (ANALYZE, BUFFERS)` → find
  worst node → hypothesize one fix → apply one change → re-measure hot
  + cold cache.
- **EXPLAIN read-out glossary** covering Seq Scan, Index Scan, Index
  Only Scan, Bitmap Index/Heap Scan, Nested Loop, Hash Join, Merge
  Join, Sort, HashAggregate / Group Aggregate, Materialize, and CTE
  Scan — including the *Plan Rows vs Actual Rows* and *Rows Removed by
  Filter* diagnostic rules.
- **Index design** — B-tree / Hash / GIN / GiST / BRIN; the
  **leftmost-prefix rule** with worked truth table; **covering /
  `INCLUDE`** indexes; **partial** and **expression** indexes; the
  *equality → range → sort* column-order heuristic.
- **12 indexing pitfalls** (low cardinality, function-wrap, OR chains,
  implicit cast, wrong column order, over-indexing, skew without
  stats, stale stats, `LIKE '%x'`, missing partial, dead indexes,
  invalid after failed `CONCURRENTLY`).
- **Cardinality & statistics** — PG `ANALYZE`,
  `default_statistics_target`, extended statistics; MySQL 8 `ANALYZE
  TABLE` + histograms.
- **N+1 detection + 4 fixes** — eager loading (Rails / Django /
  Hibernate / EF Core / SQLAlchemy), batch `IN (...)`, single JOIN with
  grouped aggregate, GraphQL DataLoader.
- **Anti-patterns** — `SELECT *`, `OFFSET large_value`, `OR` chains,
  scalar subquery in `SELECT`, `NOT IN` with NULLs, `LIKE '%abc%'`,
  `DISTINCT` masking joins, `ORDER BY rand()`, mega `IN (...)` lists,
  uncorrelated subqueries.
- **Caching & memory knobs** — PG `shared_buffers`,
  `effective_cache_size`, `work_mem`, `maintenance_work_mem`,
  `random_page_cost`; MySQL `innodb_buffer_pool_size`,
  `innodb_io_capacity`, `tmp_table_size`.
- **Modern (2025) features** — PG JIT, parallel query, partitioning;
  MySQL 8 hash join, invisible indexes, histograms; prepared statements
  and the parameter-sniffing / plan-instability caveat.
- **Red-flag quick scan** and severity model
  (⛔ Critical / 🟠 High / 🟡 Medium / 🟢 Low / ℹ️ Info).
- Structured output format: verdict banner (✅ / 🟡 / 🟠 / ⛔), plan
  summary table, diagnosis, ordered fix plan with exact `CREATE INDEX
  [CONCURRENTLY]` DDL and before/after query rewrites, re-measure
  protocol, and risk notes (build time / lock impact / write
  amplification / parameter sniffing / DML EXPLAIN warning).
- Honest scope-and-limits block at the top of `skill.md`, including
  the ⚠️ "`EXPLAIN ANALYZE` on DML performs the write" warning.
- Two worked example reports: a PostgreSQL slow query (Seq Scan +
  missing join-side index + sort spill) and a Django ORM N+1
  (12,438 queries/min collapsed to 1).
- "Educational engineering guidance, not affiliated with or endorsed by
  Anthropic" disclaimer in both `skill.md` and `README.md`.
- CI validator (`scripts/validate_skill.py`) and GitHub Actions
  workflow (`.github/workflows/validate.yml`).

[1.0.0]: https://github.com/Viprasol-Tech/sql-optimizer/releases/tag/v1.0.0
