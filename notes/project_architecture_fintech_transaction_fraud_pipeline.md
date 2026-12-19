# Project Architecture: FinTech Transaction Ingestion & Fraud Pipeline

**Target Stack (Local):** Linux (Ubuntu) · Docker · LocalStack · Terraform · Python (`venv`)  
**Target Stack (Real AWS Parity):** S3 · SNS · SQS (+ DLQ) · DynamoDB · ECS/EC2 (Docker Worker) · AWS Lambda · CloudWatch · IAM · VPC

---

## 1. High-Level System Diagram

This diagram shows how data moves through the platform, where bad or duplicate data is isolated, and how the compute layer interacts with storage and messaging.

```text
+-----------------------------------------------------------------------------+
|                        LOCAL HOST (Ubuntu / Docker)                         |
|                                                                             |
|  [ Python Producer (CLI) ]                                                  |
|    Generates JSON/CSV batches:                                              |
|    - Valid txns   - Duplicates   - Malformed rows   - High-value / bursts   |
|              |                                                              |
|              v  (s3:PutObject)                                              |
|  +-----------------------------------------------------------------------+  |
|  |                     LocalStack (http://localhost:4566)                |  |
|  |                                                                       |  |
|  |   [ S3: fintech-raw-transactions ]  <-- Immutable raw audit trail     |  |
|  |              |                                                        |  |
|  |              | (S3 ObjectCreated Event)                               |  |
|  |              v                                                        |  |
|  |   [ SNS: fintech-txn-events ]       <-- Fan-out / Pub-Sub topic       |  |
|  |              |                                                        |  |
|  |              v                                                        |  |
|  |   [ SQS: fintech-txn-process-queue ]  ---(maxReceiveCount: 3)---+     |  |
|  |              |                                                  |     |  |
|  |              | (poll & ack)                                     v     |  |
|  |              |                                     [ SQS: fintech-dlq ]  |
|  +--------------|--------------------------------------------------------+  |
|                 |                                                           |
|                 v                                                           |
|  [ Python Docker Worker (Container) ]                                       |
|    1. Parse SQS event -> fetch object from S3 raw bucket                    |
|    2. Validate schema & business rules                                      |
|    3. Idempotency check in DynamoDB (`transaction_status`)                  |
|    4. Run fraud rules (amount threshold, velocity, merchant check)          |
|    5. Write results:                                                        |
|       +--> Clean records  --> [ S3: fintech-processed-transactions ]        |
|       +--> Bad records    --> [ S3: fintech-quarantine-transactions ]       |
|       +--> Status ledger  --> [ DynamoDB: transaction_status ]              |
|       +--> Fraud flags    --> [ DynamoDB: fraud_alerts ]                    |
|                                      |                                      |
|                                      v                                      |
|                       [ Lambda: fraud-alerter ] (Phase 3)                   |
|                         Formats alert & logs structured event               |
+-----------------------------------------------------------------------------+
```

---

## 2. Core Components & Responsibilities

### A. Ingestion Layer (Producer)
* **What it is:** A lightweight Python CLI script running in your local `.venv`.
* **Why it exists:** Simulates partner merchants, mobile money agents, or upstream APIs dropping transaction batches into object storage.
* **Key behavior:** Deliberately mixes clean, duplicate, malformed, and suspicious transactions so you can test resilience end-to-end.

### B. Storage Layer (Amazon S3)
We split data into **three distinct buckets** (a classic data-lakehouse / Medallion pattern):
1. **`fintech-raw-transactions`** *(Bronze / Immutable)*: Stores incoming files exactly as received. Never overwritten or deleted by workers—required for regulatory audits and replaying failed pipelines.
2. **`fintech-processed-transactions`** *(Silver / Clean)*: Stores validated, enriched JSON/CSV records ready for downstream analytics.
3. **`fintech-quarantine-transactions`** *(Isolation)*: Stores malformed rows alongside an error reason (e.g., `missing_amount`, `invalid_currency`) so engineers can inspect and fix bad payloads without halting the whole batch.

### C. Event & Messaging Layer (SNS + SQS + DLQ)
* **`fintech-txn-events` (SNS Topic):** Decouples S3 from consumers. Today only one SQS queue subscribes; tomorrow an analytics or compliance team can subscribe their own queue without changing S3 or the producer.
* **`fintech-txn-process-queue` (SQS Standard Queue):** Buffers bursts of uploaded files so the worker processes at a steady pace.
* **`fintech-txn-dlq` (Dead-Letter Queue):** If a message fails processing `3` times (configured via `redrive_policy`), SQS automatically routes it to the DLQ for investigation instead of looping forever.

### D. Database Layer (Amazon DynamoDB)
We use two focused NoSQL tables:

| Table Name | Partition Key (`PK`) | Sort Key (`SK`) | Key Attributes | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| **`transaction_status`** | `transaction_id` (String) | *(none)* | `status` (`PROCESSED`, `DUPLICATE`, `QUARANTINED`, `FLAGGED`), `amount`, `currency`, `processed_at`, `source_file` | Fast $O(1)$ idempotency checks & audit lookups |
| **`fraud_alerts`** | `account_id` (String) | `created_at` (String) | `transaction_id`, `rule_triggered`, `risk_score`, `amount`, `merchant_id` | Query all suspicious events for a specific account over time |

### E. Compute Layer (Docker Worker + Lambda)
* **Dockerized Python Worker (Phase 2):** Long-running container that polls SQS, enforces idempotency, evaluates fraud rules, and persists outputs. Mirrors an **ECS Fargate** or **EC2 Docker** deployment in real AWS.
* **AWS Lambda `fraud-alerter` (Phase 3):** Lightweight serverless function triggered on flagged events to format notifications and emit structured logs. Mirrors real serverless glue code.

---

## 3. Repository Structure (Senior Engineer Layout)

Keep infrastructure, application code, tests, and documentation cleanly separated inside one Git repo (`~/fintech-cloud-pipeline`):

```text
fintech-cloud-pipeline/
├── .github/workflows/       # CI/CD pipelines (Phase 5)
├── docs/
│   ├── architecture.md      # Architecture decisions & diagrams
│   └── study-notes/         # Your <=3h study interlude notes
├── infra/                   # Terraform Infrastructure as Code
│   ├── modules/             # Reusable modules (storage, messaging, compute)
│   ├── main.tf
│   ├── variables.tf
│   ├── outputs.tf
│   └── providers.tf
├── src/
│   ├── producer/            # Batch transaction generator
│   ├── worker/              # Dockerized SQS consumer + Dockerfile
│   └── lambda_alerter/      # Phase 3 Lambda handler
├── tests/                   # pytest unit & integration tests
├── docker-compose.yml       # LocalStack (or reference to your local setup)
├── .gitignore
└── README.md
```

---

## 4. Local vs. Real AWS Parity

| Layer | Local (21-Day Hackathon) | Real AWS Production |
| :--- | :--- | :--- |
| **Endpoint** | `http://localhost:4566` (LocalStack) | Default regional AWS endpoints |
| **Object Storage** | LocalStack S3 (`fintech-*`) | Globally unique S3 buckets + KMS encryption + Lifecycle policies |
| **Worker Compute** | Docker container on Ubuntu | ECS Fargate service or EC2 Auto Scaling Group in **private subnets** |
| **Security / IAM** | Simulated IAM policies | Strict least-privilege IAM Roles & Policies + Secrets Manager |
| **Networking** | Docker bridge / `localhost` | VPC, Public/Private Subnets, NAT Gateway, VPC Endpoints for S3/DynamoDB |
| **Observability** | Structured JSON stdout logs | Amazon CloudWatch Logs + Alarms (e.g., `DLQ depth > 0`) |