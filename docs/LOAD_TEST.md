# Load test: a whole class at once

`tools/load_test.py` starts the app with an empty database and simulates a class. Each phone registers, refreshes every 3 seconds, checks in, answers a poll and sometimes posts in the forum. In the check-in step **all phones report the same sound code at the same instant**, as they do in a real class.

It checks speed and also **correctness**: is everyone who checked in marked present?

## Results
Measured on 2026-12-29 on one laptop, which ran both the server and the simulated phones.

**Before** (the Ex2 version, commit `d82b8fc`):

| Phones | Failed requests | Marked present | Poll answers | Check-in p50 / p95 | Refresh p50 / p95 |
|---|---|---|---|---|---|
| 40 | 30 of 308 | **25 / 40** | 36 / 40 | 122 / 217 ms | 9 / 184 ms |
| 100 | 102 of 759 | **68 / 100** | 82 / 100 | 275 / 488 ms | 10 / 437 ms |
| 200 | 274 of 1503 | **118 / 200** | 154 / 200 | 461 / 1208 ms | 15 / 764 ms |

**After:**

| Phones | Failed requests | Marked present | Poll answers | Check-in p50 / p95 | Refresh p50 / p95 |
|---|---|---|---|---|---|
| 40 | 0 of 307 | **40 / 40** | 40 / 40 | 66 / 104 ms | 6 / 87 ms |
| 100 | 0 of 755 | **100 / 100** | 100 / 100 | 88 / 145 ms | 6 / 117 ms |
| 200 | 0 of 1514 | **200 / 200** | 200 / 200 | 155 / 311 ms | 6 / 249 ms |

**After, limited like a small cloud account** (`THREADS=1 SQLITE_JOURNAL=DELETE`):

| Phones | Failed requests | Marked present | Poll answers | Check-in p50 / p95 | Refresh p50 / p95 |
|---|---|---|---|---|---|
| 40 | 0 of 308 | **40 / 40** | 40 / 40 | 195 / 300 ms | 8 / 209 ms |
| 100 | 0 of 751 | **100 / 100** | 100 / 100 | 318 / 579 ms | 9 / 509 ms |

p50 is the typical phone; p95 is what the slowest 5% waited at least.

## What was wrong
Flask handles every phone in its own thread, but all threads shared **one** SQLite connection. One phone's query replaced another's result in the middle, which gave errors such as `sqlite3.InterfaceError: bad parameter or other API misuse`. The 54 tests of Ex2 passed, because they send one request at a time.

## What we changed
1. **One connection per thread** (`Database` in `app/db.py`). The services did not change, because they only call `db.execute`.
2. **WAL mode**, so phones can read while another phone writes.
3. **waitress**, a production server, instead of Flask's development server.
4. **Fewer queries:** the dashboard made two queries per student on every refresh; now it makes two in total.
5. **A test that fails on the old design:** 40 threads check in together (`test_a_whole_class_checks_in_at_the_same_moment`). GitHub also runs the 40-phone simulation on every push.

## Limits of this test
- Simulated phones on the same computer: no Wi-Fi, no tunnel, and no microphones. It shows that the *server* copes with a class, not that every phone hears the sound.
- The "small cloud account" row imitates the limits on our laptop. It is not a measurement of a real cloud host.
- Results vary between runs and computers. Compare before and after, not the exact numbers.

## Run it
```bash
py tools/load_test.py                    # 40, 100 and 200 phones, about a minute
py tools/load_test.py --phones 60
py tools/load_test.py --app-dir ../old   # another copy of the code
```
