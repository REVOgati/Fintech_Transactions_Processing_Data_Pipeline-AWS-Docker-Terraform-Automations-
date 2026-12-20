variable "aws_region" {
  description = "AWS region for all provisioned resources"
  type        = string
  default     = "us-east-1"
}

variable "localstack_endpoint" {
  description = "Endpoint URL for the running LocalStack gateway"
  type        = string
  default     = "http://localhost:4566"
}

variable "project_prefix" {
  description = "Naming prefix applied to all resources for clean separation"
  type        = string
  default     = "fintech-cloud-pipeline"
}

variable "environment" {
  description = "Deployment environment tag (e.g., local, dev, prod)"
  type        = string
  default     = "local"
}