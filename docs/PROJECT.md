# Course project: from a demo to a product

**Assignment:** "Improve one of the above assignments." We chose **Ex2**, the web-based teaching tool.

## Goal
In Ex2 the tool worked in a demo with a few phones. The project makes it something a lecturer can rely on every week with a full class. We did not add a new kind of feature. We looked for what breaks in real use, measured it, and fixed it.

## Specification
| ID | Requirement | How it is checked | Status |
|---|---|---|---|
| P-1 | When 200 phones check in at the same instant, all are marked present and no request fails | `tools/load_test.py` | ✅ |
| P-2 | 95% of the phones get their check-in answer within 1 second (200 phones, server only) | `tools/load_test.py`: 311 ms | ✅ |
| P-3 | A database file from any earlier version opens without losing courses, attendance, polls or posts | `tests/test_product.py` | ✅ |
| P-4 | The original file is kept, and a failed upgrade changes nothing | `tests/test_product.py` | ✅ |
| P-5 | The tool can run at a fixed public address | Docker image, `wsgi.py`, [DEPLOY.md](DEPLOY.md) | 🔧 Ready, not deployed yet |
| P-6 | On a public address, the lecturer PIN can't be guessed by trying | Login tests | ✅ |
| P-7 | A recording becomes a transcript and teaching feedback without copying text | Tests with a fake AI | 🔧 Built, not tried with a real provider |
| P-8 | A recording is not kept on the server after it is transcribed | `tests/test_product.py` | ✅ |
| P-9 | Every push is tested on Windows and Linux | GitHub Actions | 🔧 Ready, runs from the first push |
| P-10 | The laptop start script never uses an address that is known to be offline | Run once with a real tunnel: the address answered. Replacing a dead address was not triggered in the test | ✅ |

The decisions and their reasons are D-25 to D-28 in the [SRS](SRS.md).

## Milestones
| # | Milestone | Result | Status |
|---|---|---|---|
| 1 | **Measure** the Ex2 version with a simulated class | Found a serious bug: 25 of 40 students marked present | ✅ 29.12 |
| 2 | **Correct under load** | 200 of 200, and the slow check-ins are about 4 times faster ([LOAD_TEST.md](LOAD_TEST.md)) | ✅ 29.12 |
| 3 | **Upgrades** of old database files | The failure from a teammate's laptop is now a test | ✅ 29.12 |
| 4 | **Recordings** to teaching feedback | Background job for Gemini and OpenAI | ✅ Built 29.12 |
| 5 | **Automatic tests and cloud setup** | GitHub Actions, Docker, deployment guide | ✅ Built 29.12 |
| 6 | **Go live:** deploy, try a real recording, rehearse with real phones | | ⬜ Next |

## Before and after, in one sentence each
- **Ex2:** we built a demo that works.
- **Project:** we found out that with a full class it did not, and turned it into something that does.

## Left for the future
Accounts for several lecturers, importing from Moodle and Zoom, and following a course over the whole semester.
