# Course project: from a demo to a product

**Assignment:** "Improve one of the above assignments." We chose **Ex2**, the web-based teaching tool.

## Goal
In Ex2 the tool worked in a demo with a few phones. The project makes it something a lecturer can rely on every week with a full class. First we looked for what breaks in real use, measured it, and fixed it. Then we asked what is missing for a lecturer **we have never met** to use it without us: an account, a home page and a guided start.

## Specification
| ID | Requirement | How it is checked | Status |
|---|---|---|---|
| P-1 | When 200 phones check in at the same instant, all are marked present and no request fails | `tools/load_test.py` | ✅ |
| P-2 | 95% of the phones get their check-in answer within 1 second (200 phones, server only) | `tools/load_test.py`: 311 ms | ✅ |
| P-3 | A database file from any earlier version opens without losing courses, attendance, polls or posts | `tests/test_product.py` | ✅ |
| P-4 | The original file is kept, and a failed upgrade changes nothing | `tests/test_product.py` | ✅ |
| P-5 | The tool can run at a fixed public address | Docker image, `wsgi.py`, [DEPLOY.md](DEPLOY.md) | ✅ Online since 2026-12-29 |
| P-6 | On a public address, passwords can't be guessed by trying | Login tests | ✅ |
| P-7 | A recording becomes a transcript and teaching feedback without copying text | Tests with a fake AI | 🔧 Built, not tried with a real provider |
| P-8 | A recording is not kept on the server after it is transcribed | `tests/test_product.py` | ✅ |
| P-9 | Every push is tested on Windows and Linux | GitHub Actions | ✅ |
| P-10 | The laptop start script never uses an address that is known to be offline | Run once with a real tunnel: the address answered. Replacing a dead address was not triggered in the test | ✅ |
| P-11 | Several lecturers share one server, and none can reach another's data | `tests/test_accounts.py`: every lecturer address is tried by another lecturer | ✅ |
| P-12 | A new lecturer gets from the home page to a first check-in without help | Walked through in a browser by us. **Not tried yet by a lecturer who doesn't know the tool** | 🔧 |
| P-13 | A lecturer can delete a lecture, a course, or the account, with all its data | `tests/test_accounts.py` | ✅ |
| P-14 | The Excel file downloads whatever a lecture is called | `tests/test_reliability.py` | ✅ |
| P-15 | On the free cloud host, asking for AI feedback during a check-in does not hold up the class | `tests/test_reliability.py`, with a fake AI. Not tried on the live site | 🔧 |

The decisions and their reasons are D-25 to D-43 in the [SRS](SRS.md).

## Milestones
| # | Milestone | Result | Status |
|---|---|---|---|
| 1 | **Measure** the Ex2 version with a simulated class | Found a serious bug: 25 of 40 students marked present | ✅ 29.12 |
| 2 | **Correct under load** | 200 of 200, and the slow check-ins are about 4 times faster ([LOAD_TEST.md](LOAD_TEST.md)) | ✅ 29.12 |
| 3 | **Upgrades** of old database files | The failure from a teammate's laptop is now a test | ✅ 29.12 |
| 4 | **Recordings** to teaching feedback | Background job for Gemini and OpenAI | ✅ Built 29.12 |
| 5 | **Automatic tests and cloud setup** | GitHub Actions, Docker, deployment guide | ✅ Built 29.12 |
| 6 | **Accounts, home page and first-course guide** | Two lecturers on one server, fully separate | ✅ Built 29.12 |
| 7 | **Go live:** ✅ deployed (2026-12-29). Left: try a real recording, rehearse with several real phones | | 🔄 In progress |

## Before and after, in one sentence each
- **Ex2:** we built a demo that works.
- **Project:** we found out that with a full class it did not, and turned it into something that does.

## Left for the future
Self-service password reset by email, sharing a course between lecturers, importing from Moodle and Zoom, and following a course over the whole semester.
