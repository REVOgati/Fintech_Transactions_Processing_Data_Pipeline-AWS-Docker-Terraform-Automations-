# Cloud & Platform Engineering Mini-Hackathon Plan

**Stack:** Linux (Ubuntu) · Git (CLI + VS Code) · Docker · Python (`venv`) · LocalStack(AWS Emulator) · Terraform · CI/CD
**Selected Project:** **Automated FinTech / Banking/ M-pesa-like Transaction Ingestion & Fraud Pipeline** 

**Goal:** Build an end-to-end, event-driven data platform locally that maps directly to real AWS production architectures and interview talking points.

---

## 1. Deep Dive: Option A (FinTech Transaction & Fraud Pipeline)

### The Real-World Scenario
Think of a mobile money platform or payment processor (like M-Pesa or a bank) receiving batches of transactions (CSV/JSON) from partner merchants, POS terminals, or APIs every minute:
* Some files are clean and valid.
* Some files contain **malformed rows** (missing amount, negative numbers, broken JSON).
* Some transactions are **duplicates** (network retries sending the exact same `transaction_id` twice).
* A few transactions look **suspicious** (e.g., sudden high-value transfer or rapid bursts from the same account).

In production, you **cannot** drop money records, **cannot** double-charge a customer, and **must** keep an immutable raw audit trail for compliance/regulators.

### End-to-End Architecture Flow
```text
[ Python Producer (Batch CSV/JSON Generator) ]
                    |
                    v
      [ S3: raw-transactions bucket ]   <-- Immutable audit trail (never modified)
                    |
         (S3 ObjectCreated Event)
                    v
          [ SNS: txn-events topic ]     <-- "Megaphone" (broadcasts to subscribers)
             /                \
            v                  v
 [ SQS: txn-process-queue ]   (Future: Audit / Analytics subscriber)
      |            \
      |             +--> [ SQS: txn-dlq ] <-- Dead-Letter Queue (broken payloads after retries)
      v
 [ Python Docker Worker / Lambda ]
      |
      +--> 1. Validate schema & check duplicate (idempotency via DynamoDB)
      +--> 2. Run simple fraud rules (high amount / velocity / blacklisted merchant)
      +--> 3. Write outcomes:
             - S3: processed-transactions/  (clean enriched data)
             - S3: quarantine-transactions/ (bad data for manual review)
             - DynamoDB: transaction_status (fast lookup by transaction_id)
             - DynamoDB: fraud_alerts       (flagged suspicious records)
```

### Why Each AWS Service Exists Here
* **S3 (Object Storage):** Three logical buckets (or prefixes):
  * `raw-transactions`: Source of truth. If your code has a bug later, you can replay from raw.
  * `processed-transactions`: Clean, validated records ready for analytics/downstream apps.
  * `quarantine-transactions`: Bad/malformed records separated so they don't crash the pipeline.
* **SNS (Pub/Sub):** Decouples S3 from consumers. Later, if the Finance team wants a second copy of every event, they subscribe to SNS without you touching S3 or your worker.
* **SQS (Queue + Dead-Letter Queue):** Buffers spikes so a surge of 10,000 transactions doesn't overwhelm your Python worker. If a message fails processing 3 times, SQS moves it to the **DLQ** so one bad file doesn't block the whole line.
* **DynamoDB (NoSQL):** Stores `transaction_status` (keyed by `transaction_id` for millisecond duplicate checks) and `fraud_alerts` (keyed by `account_id` + `timestamp`).
* **Dockerized Python Worker $\rightarrow$ Lambda:** You start with a long-running containerized worker (similar to ECS/EC2), then introduce Lambda for lightweight event-driven tasks like sending/logging fraud alerts.

### Core Interview Concepts You Will Master
1. **Idempotency:** How to guarantee a transaction sent twice is only processed once (DynamoDB conditional writes / status checks).
2. **Dead-Letter Queues (DLQs) & Poison Pills:** How to isolate bad messages instead of letting them crash consumers in an infinite loop.
3. **Decoupling (Fan-Out Pattern):** Why `S3 → SNS → SQS` is far more resilient than having a script directly call an API.
4. **Immutable Raw Layer:** Why data engineers never overwrite raw ingested files.
5. **Security & Compliance Basics:** Least-privilege IAM policies, encryption at rest for S3/DynamoDB, and keeping secrets out of Git.

---

## 2. The 5-Phase Hackathon Roadmap

Each phase is treated like a mini-sprint: we build it, commit it cleanly via **Linux Git CLI**, verify it works, write a short `README` note, and **close it out** before leveling up.

| Phase | Sprint Focus | Key Tools & Concepts Learned | Real-World / Interview Parity |
| :--- | :--- | :--- | :--- |
| **Phase 1: Foundations & IaC** | Git workflow, Python `venv`, Terraform basics (`provider`, `variables`, `outputs`, `state`), S3 + DynamoDB + SQS (+ DLQ) + SNS. | LocalStack endpoint wiring, Terraform lifecycle (`init`, `plan`, `apply`, `destroy`), NoSQL vs. Object storage, basic Git branching/PRs. | Mirrors how platform teams provision isolated `dev` environments from zero using Infrastructure as Code. |
| **Phase 2: Containerized Data Pipeline** | Build a Python transaction producer & consumer worker packaged as a **Docker image**. Wire S3 $\rightarrow$ SNS $\rightarrow$ SQS $\rightarrow$ Worker $\rightarrow$ DynamoDB. | Event-driven architecture, idempotency, retries & DLQs, Dockerfiles, environment variables, structured JSON logging. | Mirrors real microservices running in ECS/EKS consuming SQS queues instead of tightly coupled APIs. |
| **Phase 3: Serverless & Compute Evolution** | Add **AWS Lambda** (for instant fraud alert notifications / summary metrics) alongside your Dockerized worker, plus EventBridge scheduled summaries. | Comparing Containers (EC2/ECS) vs. Serverless (Lambda), cold starts, packaging Python dependencies, CloudWatch Logs. | Classic architecture trade-off question in Cloud Engineer interviews: *When do you use Lambda vs. a Container?* |
| **Phase 4: Security, Networking & Real-AWS Parity** | Least-privilege **IAM policies**, S3 encryption/lifecycle rules, Terraform modules for **VPC/Subnets/Security Groups**, and EC2/AMI launch templates. | IAM JSON policies (`Action`, `Resource`, `Principal`), private vs. public subnets, NAT, security groups, secrets management. | Bridges the gap between LocalStack and a real AWS account so you know how to lock down production safely. |
| **Phase 5: CI/CD, Testing & Interview Runbook** | Add `pytest` integration tests, **GitHub Actions / GitLab CI** (lint, Terraform validate, Docker build), and a crisp architecture diagram + README. | Shift-left testing, automated IaC validation, reproducible local builds, explaining trade-offs like a senior engineer. | Turns your repo into a polished, shareable portfolio project you can demo live in interviews. |

---

## 3. Linux + Git Workflow Habit (Senior Engineer Style)
Throughout all 5 phases, we will use:
* **VS Code** for editing code, viewing diffs, and reading files.
* **Ubuntu Terminal** for `git status`, `git checkout -b phase-1-infra`, `git add -p`, `git commit`, `git log --oneline --graph`, Docker builds, `terraform plan/apply`, and `awslocal` checks.