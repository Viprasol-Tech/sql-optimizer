# Example — Django ORM N+1: 12,438 queries in 60 seconds

> Illustrative walkthrough. App code, query counts, and timings are
> fabricated for teaching. Always re-measure against your real data and
> log streams.

## The user's prompt

> "This Django view takes 8 s on the country=IN page. `pg_stat_statements`
> shows one query running 12,438 times in the last 60 s. Postgres 15,
> Django 4.2."

```python
# views.py
def country_users(request, country):
    users = User.objects.filter(country=country)
    rows = []
    for u in users:                              # one big SELECT on users
        rows.append({
            "email": u.email,
            "order_count": u.orders.count(),     # one COUNT per user — N+1
        })
    return JsonResponse({"users": rows})
```

`pg_stat_statements` (top by total time, last 60 s, illustrative):

| queryid | calls | total_exec_time (ms) | mean_exec_time (ms) | query |
|---|---|---|---|---|
| `…a1b2` | 60 | 18,200 | 303.3 | `SELECT … FROM users WHERE country = $1` |
| `…c3d4` | **12,438** | 412,800 | 33.2 | `SELECT count(*) AS "__count" FROM "orders" WHERE "orders"."user_id" = $1` |

## Step 1 — Intake

- **Engine:** PostgreSQL 15. **ORM:** Django 4.2.
- **Tables:** `users` ~ 1M rows; `orders` ~ 40M rows; indexes already
  exist on `users(country)` and `orders(user_id)`.
- **What "slow" means:** p95 latency 8 s; target sub-500 ms.
- **Workload:** hot OLTP web endpoint.

The N+1 signal is unambiguous: a **single prepared statement** is firing
**12,438 times per minute** with a small mean execution time (33 ms).
That's not a slow query — that's many fast queries that should have been
one query.

## Step 2 — The 6-step workflow applied

1. **Reproduce on real data** — confirmed: hitting `/country/IN/` once
   produces one `users` query and ~750 `orders count` queries (one per
   user matching `country='IN'`).
2. **Capture the plan** — each individual `COUNT` is cheap (`Index Only
   Scan` on `idx_orders_user_id`, < 1 ms). The pathology is not the
   per-query plan; it is the **round-trip count**.
3. **Diagnose the worst node** — there is no single worst node. The
   worst *pattern* is the loop. **Total wall time = N × (round-trip
   latency + execution time)** dominates.
4. **Hypothesize** — collapse N+1 into 1 query with a `GROUP BY` and an
   aggregate, or into 2 queries with `prefetch_related`.
5. **Fix one thing** — apply the `annotate(Count(...))` rewrite below.
6. **Re-measure** — `pg_stat_statements` calls per minute should drop
   from ~12.5k to ~60 (one per page load).

## Step 3 — Plan summary

| Layer | "Node" | Count per request | Time per "node" | Total |
|---|---|---|---|---|
| App | Python loop | 1 | ~50 ms | 50 ms |
| SQL | `SELECT … FROM users` | 1 | 300 ms | 300 ms |
| SQL | `SELECT count(*) … WHERE user_id = $1` | **~750** | 1 ms exec + ~9 ms RTT | **~7,500 ms** |
| **Total** | | | | **~7.85 s** 🚩 |

The N+1 query is per-row efficient (Index Only Scan) but the **750×
round-trip overhead is the bill**.

## Step 4 — The diagnosis

This is a textbook **N+1**: a parent SELECT on `users` followed by one
child SELECT per parent row. Django evaluates `u.orders.count()`
eagerly inside the loop, so each iteration is a separate SQL round trip.
Adding indexes won't help — the existing `orders(user_id)` index is
already used; the cost is in the round-trip count and Python/DB context
switches.

## Step 5 — Fix plan

### 🟠 Verdict: **High wins available**

> Verdict because the database is doing trivial work efficiently — the
> latency is round-trip multiplication. A single SQL rewrite collapses
> ~750 queries into 1.

### Preferred fix — single SQL with aggregate annotation

```python
# views.py — N+1 fixed
def country_users(request, country):
    users = (
        User.objects
            .filter(country=country)
            .annotate(order_count=Count("orders"))
            .values("email", "order_count")
    )
    return JsonResponse({"users": list(users)})
```

Django emits one SQL statement:

```sql
SELECT u.email, COUNT(o.id) AS order_count
FROM users u
LEFT JOIN orders o ON o.user_id = u.id
WHERE u.country = 'IN'
GROUP BY u.id, u.email;
```

This is **one round trip, one plan, one Index Scan on `users(country)`
joined to an Index-Only Scan on `orders(user_id)`** — the same per-row
work the loop was doing, batched.

### Alternative — when you need the rows, not just a count

If the page actually renders the orders themselves:

```python
users = (
    User.objects
        .filter(country=country)
        .prefetch_related("orders")   # 2 queries total: users, then a single IN(...) on orders
)
for u in users:
    rows = list(u.orders.all())       # served from prefetch — no extra SQL
```

`prefetch_related` issues exactly **2 queries** regardless of N: one for
users, then one `SELECT … FROM orders WHERE user_id IN (id1, id2, …,
id_N)`. Use this when you need the child rows; use `annotate(Count(...))`
when you only need a count or sum.

### Re-measure protocol

```sql
-- 1. Reset stats baseline
SELECT pg_stat_statements_reset();

-- 2. Drive load — hit the endpoint 100 times, varying country.

-- 3. Inspect:
SELECT calls, mean_exec_time, total_exec_time, query
FROM pg_stat_statements
ORDER BY total_exec_time DESC
LIMIT 10;
```

Expected change:

- `SELECT count(*) FROM orders WHERE user_id = $1` should drop to a
  handful of calls (or zero, if `annotate` replaced all N+1 sites) — not
  thousands.
- The new aggregated query should show up with `calls ≈ requests` and
  `mean_exec_time` similar to the per-row query but **one row per
  request** instead of N.

Confirm in Django too:

```python
from django.db import connection
print(len(connection.queries))  # before: ~N+1, after: 1 (annotate) or 2 (prefetch)
```

### Risk notes

- `annotate(Count("orders"))` produces a `LEFT JOIN orders + GROUP BY` —
  if `orders` is enormous and the join is unselective, the single query
  can be heavier than the per-row count. Always re-EXPLAIN.
- `prefetch_related("orders")` pulls **all** order rows into memory for
  the matched users. If a user has 10k orders, paginate or slice
  (`Prefetch(..., queryset=Order.objects.filter(...).order_by(...)[:50])`).
- Watch for **other N+1 sites** in the same template / serializer
  (`.user.profile`, `.user.team`, etc.) — fixing one is rarely enough.
  Django Debug Toolbar and `django-silk` will find the rest.
- For DRF, `serializer.SerializerMethodField` is a classic N+1 hiding
  place — pre-compute on the queryset with `annotate` instead.
- For GraphQL endpoints, the right fix is **DataLoader-style batching**
  per resolver, not a single mega-JOIN.

---

> I cannot run this code against your live database or production
> traffic. The query counts and timings above are illustrative —
> re-measure with `pg_stat_statements` (reset → drive load → inspect) and
> Django's `connection.queries` after each change. Index changes slow
> writes; an aggregate join is not always faster than two queries —
> verify with `EXPLAIN (ANALYZE, BUFFERS)`.
