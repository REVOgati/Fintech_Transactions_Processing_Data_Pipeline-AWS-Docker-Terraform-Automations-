terraform {
  required_version = ">= 1.5.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region     = var.aws_region
  access_key = "test"
  secret_key = "test"

  # Skip real AWS account/credential checks when targeting LocalStack
  skip_credentials_validation = true
  skip_metadata_api_check     = true
  skip_requesting_account_id  = true

  # Force path-style S3 addressing (bucket name in URL path) for LocalStack reliability
  s3_use_path_style = true

  # Route all required AWS service API calls to LocalStack
  endpoints {
    s3       = var.localstack_endpoint
    dynamodb = var.localstack_endpoint
    sns      = var.localstack_endpoint
    sqs      = var.localstack_endpoint
    iam      = var.localstack_endpoint
    lambda   = var.localstack_endpoint
    logs     = var.localstack_endpoint
    sts      = var.localstack_endpoint
  }
}
