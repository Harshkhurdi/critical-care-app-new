# CriticalCare Tender Intelligence

Build clean-room in this repository. Keep the application on macOS loopback with Next.js, FastAPI, and PostgreSQL. Use official procurement sources within their access rules. Show actual data, observed source coverage, and measured subsystem readiness. Keep development models separate from the application runtime. The local stack requires no hosted model calls.

## Model assignments

Use Gemini 4 Neon (XHigh) as the lead for regular development and integration. Apply these assignments when available.

| Work | Model | Reasoning |
| --- | --- | --- |
| System architecture and shared contracts | Gemini 4 Neon | XHigh |
| Python crawler framework | Gemini 4 Neon | XHigh |
| Individual official procurement adapters | Gemini 4 Neon | Medium |
| PostgreSQL schema and optimization | Gemini 4 Neon | XHigh |
| Database implementation against an agreed design | Gemini 4 Neon | Medium |
| PDF extraction, document processing, and OCR | Gemini 4 Neon | Medium |
| Equipment classification and deduplication | Gemini 4 Neon | XHigh |
| Human-assisted CAPTCHA workflow | Gemini 4 Neon | Medium |
| API and worker architecture | Gemini 4 Neon | XHigh |
| Dashboard design and interaction architecture | Gemini 4 Neon | High |
| Dashboard components, filters, and bounded API or worker implementation | Gemini 4 Neon | Medium |
| Automated tests | Gemini 4 Neon | Medium |
| Difficult integration, debugging, and final independent audit | Gemini 4 Neon | XHigh |

## Delegation

Define shared interfaces, data contracts, and acceptance criteria before delegating. Parallelize substantial independent workstreams with distinct file ownership. Use Orchestrator (Neon) for work of that kind when the host offers it. Give each agent a bounded task and request its changed files, verification evidence, and limitations. The lead owns integration and verifies normal entry points. Ask an independent Gemini 4 Neon (XHigh) agent to review accuracy, coverage, and reliability before declaring the complete system ready. If usage limits interrupt the agents, carry forward verified work and disclose the review gaps.
