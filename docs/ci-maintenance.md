# CI dependency and media-tool maintenance

## 2026-11-01 repair

[Scheduled run 40288605267](https://github.com/SkyNotSilent/insightcut-jianying-image-video/actions/runs/40288605267) passed the backend's 426 tests and the frontend tests, but failed both dependency audits. Its full-stack job never reached Playwright: the Ubuntu Azure mirror delivered FFmpeg dependencies slowly until the job's 20-minute timeout. Treat test failures, dependency alerts, and installation stalls as separate evidence.

The repair updates the affected npm lock entries within their existing supported ranges. The backend updates aiohttp, certifi, filelock, multidict, Pillow, and urllib3; aiohttp also requires a newer yarl. A fresh audit also found newer alerts in litellm 1.100.1 (CVE-2026-114612) and msgpack 1.2.2 (CVE-2026-114613); targeted patch upgrades address these as well. Directly declared security minimums are raised. Filelock and Pillow cross major versions, so audit success alone cannot establish compatibility: run the backend tests, cross-platform filesystem CI, and real media/draft verification.

### Reproduce dependency maintenance

From `ai-kepu-video-web/frontend`, use:

```sh
npm audit --package-lock-only --audit-level=high
npm audit fix --package-lock-only
npm ci
```

If npm 10's Arborist crashes with `Cannot read properties of null (reading 'edgesOut')`, use the compatible npm 11 CLI on Node.js 22:

```sh
npx -y npm@11 audit fix --package-lock-only
```

Inspect the resulting lock diff. Do not use `--force` or change the audit threshold. At the November repair, the lock retained five moderate findings in the ESLint/minimatch dependency chain ([GHSA-g3hv-75wg-m249](https://github.com/advisories/GHSA-g3hv-75wg-m249)); a supported upstream update now resolves that chain without a forced ESLint downgrade.

From `ai-kepu-video-server`, regenerate the universal Python 3.11 lock with hashes and targeted upgrades:

```sh
uv pip compile requirements-dev.txt --python-version 3.11 --universal \
  --generate-hashes --output-file requirements-dev.lock \
  --upgrade-package aiohttp --upgrade-package certifi \
  --upgrade-package filelock --upgrade-package 'multidict>=6.9.1,<7' \
  --upgrade-package pillow --upgrade-package urllib3 \
  --upgrade-package 'litellm>=1.101.6,<1.102' \
  --upgrade-package 'msgpack>=1.2.3,<1.3'
python -m pip install --require-hashes -r requirements-dev.lock
python -m pip check
pip-audit --disable-pip --no-deps -r requirements-dev.lock
```

Review transitive changes and all platform markers. Do not hand-edit package hashes or suppress vulnerability IDs.

### Linux media tools

Both Linux media jobs call `scripts/install_ci_media_tools.sh`; the backend adds `--pdf`. The helper runs `ffmpeg` and `ffprobe` (plus `pdftotext` and `pdftoppm` for PDF support) before deciding whether installation is needed, and verifies them again afterward. A successful package-manager exit alone is insufficient.

When tools are missing or broken, APT uses an isolated temporary source list pointing to official Ubuntu archive/security HTTPS mirrors. Distribution signature verification stays enabled. APT gets two retries and 30-second network timeouts; separate wall-clock limits allow 90 seconds for updating indexes and 240 seconds for installation. The workflow step allows six minutes, retaining the job's existing 20-minute limit. A continuously slow mirror therefore cannot consume the entire test budget. Failure or timeout exits nonzero.

The four offline behavior tests in `scripts/test_ci_media_tools.py` cover already-working tools, installation sources/bounds, APT failure, and broken tools after installation. Real CI validates the Linux execution path; local mocked tests do not prove mirror availability.

The weekly CI cron and weekly Dependabot schedules remain enabled. Both security audits and all browser/media checks remain required; no vulnerability ignore list or `continue-on-error` was added.

## 2026-12-24 follow-up audit

A new audit of the November lock reported nine npm findings (four moderate, three high, two critical) and 32 Python findings across filelock, LiteLLM, and Pillow. Updating the npm lock within the existing declared ranges now reports **zero npm vulnerabilities** with `npm audit --package-lock-only --audit-level=high`. Published fixes include axios 1.23.0, react-router 7.18.8, Vite 8.4.6, ESLint 10.17.0, parse5 8.1.1, and their compatible transitive dependencies. The package manifest and workflows are unchanged.

The targeted Python follow-up updates only filelock 4.2.6 → 4.3.3 and LiteLLM 1.100.5 → 1.101.6. The direct requirements now specify filelock 4.3.0 and LiteLLM 1.101.6 as the minimum versions. LiteLLM 1.101.0 fixes the newly reported CVE-2026-89032 but is itself affected by CVE-2026-114612. PyPI lists neither advisory against the supported 1.101.6 patch, which is not withdrawn. The following command targets only those two packages.

```sh
uv pip compile requirements-dev.txt --python-version 3.11 --universal \
  --generate-hashes --output-file requirements-dev.lock \
  --upgrade-package 'filelock>=4.3.0,<4.4' \
  --upgrade-package 'litellm>=1.101.6,<1.102'
```

`pip-audit` exits with status 1 for **CVE-2026-137940** in Pillow 13.0.0. The [Pillow maintainers](https://github.com/python-pillow/Pillow/security/advisories/GHSA-rr9w-vmjp-9cg9) identify 13.1.0 as the fixed version. [PyPI](https://pypi.org/project/pillow/#history) had no installable 13.1.0 release on December 24. The audit remains mandatory. When a fixed version is published, raise the requirement, regenerate the hashed lock, and rerun both the audit and media tests before merging.
