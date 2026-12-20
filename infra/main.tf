locals {
  common_tags = {
    Project     = "fintech-cloud-pipeline"
    Environment = var.environment
    ManagedBy   = "terraform"
  }
}

# =============================================================================
# 1. Storage Layer — Amazon S3 (Medallion / Quarantine Pattern)
# =============================================================================

resource "aws_s3_bucket" "raw" {
  bucket = "${var.project_prefix}-raw-transactions"
  tags   = merge(local.common_tags, { Layer = "raw" })
}

resource "aws_s3_bucket" "processed" {
  bucket = "${var.project_prefix}-processed-transactions"
  tags   = merge(local.common_tags, { Layer = "processed" })
}

resource "aws_s3_bucket" "quarantine" {
  bucket = "${var.project_prefix}-quarantine-transactions"
  tags   = merge(local.common_tags, { Layer = "quarantine" })
}

# Enable versioning on raw bucket for immutable auditability
resource "aws_s3_bucket_versioning" "raw" {
  bucket = aws_s3_bucket.raw.id
  versioning_configuration {
    status = "Enabled"
  }
}

# =============================================================================
# 2. Database Layer — Amazon DynamoDB (NoSQL)
# =============================================================================

resource "aws_dynamodb_table" "transaction_status" {
  name         = "transaction_status"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "transaction_id"

  attribute {
    name = "transaction_id"
    type = "S"
  }

  tags = local.common_tags
}

resource "aws_dynamodb_table" "fraud_alerts" {
  name         = "fraud_alerts"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "account_id"
  range_key    = "created_at"

  attribute {
    name = "account_id"
    type = "S"
  }

  attribute {
    name = "created_at"
    type = "S"
  }

  tags = local.common_tags
}

# =============================================================================
# 3. Messaging Layer — SNS Fan-Out -> SQS Queue + Dead-Letter Queue (DLQ)
# =============================================================================

resource "aws_sns_topic" "txn_events" {
  name = "${var.project_prefix}-txn-events"
  tags = local.common_tags
}

# Dead-Letter Queue isolates poison-pill messages after maxReceiveCount failures
resource "aws_sqs_queue" "txn_dlq" {
  name                      = "${var.project_prefix}-txn-dlq"
  message_retention_seconds = 1209600 # 14 days
  tags                      = local.common_tags
}

resource "aws_sqs_queue" "txn_process_queue" {
  name                       = "${var.project_prefix}-txn-process-queue"
  visibility_timeout_seconds = 60

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.txn_dlq.arn
    maxReceiveCount     = 3
  })

  tags = local.common_tags
}

# Allow SNS topic to publish messages into the SQS processing queue
resource "aws_sqs_queue_policy" "allow_sns_to_sqs" {
  queue_url = aws_sqs_queue.txn_process_queue.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Principal = { Service = "sns.amazonaws.com" }
        Action    = "sqs:SendMessage"
        Resource  = aws_sqs_queue.txn_process_queue.arn
        Condition = {
          ArnEquals = {
            "aws:SourceArn" = aws_sns_topic.txn_events.arn
          }
        }
      }
    ]
  })
}

# Subscribe the SQS queue to the SNS topic
resource "aws_sns_topic_subscription" "sqs_sub" {
  topic_arn = aws_sns_topic.txn_events.arn
  protocol  = "sqs"
  endpoint  = aws_sqs_queue.txn_process_queue.arn
}

# =============================================================================
# 4. Event Wiring — S3 ObjectCreated -> SNS Topic
# =============================================================================

resource "aws_sns_topic_policy" "allow_s3_to_sns" {
  arn = aws_sns_topic.txn_events.arn
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect    = "Allow"
        Principal = { Service = "s3.amazonaws.com" }
        Action    = "sns:Publish"
        Resource  = aws_sns_topic.txn_events.arn
        Condition = {
          ArnLike = {
            "aws:SourceArn" = aws_s3_bucket.raw.arn
          }
        }
      }
    ]
  })
}

resource "aws_s3_bucket_notification" "raw_upload_to_sns" {
  bucket = aws_s3_bucket.raw.id

  topic {
    topic_arn     = aws_sns_topic.txn_events.arn
    events        = ["s3:ObjectCreated:*"]
    filter_suffix = ".json"
  }

  depends_on = [aws_sns_topic_policy.allow_s3_to_sns]
}