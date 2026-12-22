variable "region" {
  description = "AWS region for everything in this copy of the system."
  type        = string
  default     = "ca-central-1"
}

variable "prefix" {
  description = "Put in front of every name, so this copy never clashes with the copy built by hand."
  type        = string
  default     = "tf-"
}

variable "lambda_runtime" {
  description = "Python version for the Lambda functions."
  type        = string
  default     = "python3.13"
}
