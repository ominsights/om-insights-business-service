# Contributing to om-insights-business-service

The Business Service is the authenticated backend core for OmInsights. It owns auth, business/workspace CRUD, documents/projects/KB metadata, billing, custom-tool control-plane APIs, and the UI-facing query proxy to Context Engine.

## Prerequisites

Baseline OmInsights tools: Python 3.11, Node.js 20+ for current UI/CDK tooling, AWS CLI, and Docker. Install only the tools needed by this repo.

- Python 3.11
- AWS CLI authenticated to account `119623945317`
- Docker, for Lambda packaging only
- MongoDB access for local integration work

## Configure Pip

```bash
make setup-codeartifact
```

Equivalent raw command:

```bash
aws codeartifact login --tool pip --domain ominsights --domain-owner 119623945317 --repository ominsights-python --region ap-south-1
```

## Install

```bash
make install
```

## Configure Environment

```bash
cp .env.example .env
```

Fill local values only. Never commit real secrets.

## Run Locally

```bash
make run
```

Runs FastAPI at `http://localhost:8005`.

## Test

```bash
make test
```

## Verify

```bash
make verify
```

## Shared Layer

Normal installs use `ominsights-shared==0.6.2` from CodeArtifact. Do not clone another service repo to run BS.

When editing shared locally:

```bash
make install-local-shared
```

Shared repo: https://github.com/ominsights/ominsights-shared

Platform onboarding: https://github.com/ominsights/ominsights-docs/blob/main/ONBOARDING.md
