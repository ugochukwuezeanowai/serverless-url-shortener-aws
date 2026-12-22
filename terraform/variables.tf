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

variable "alert_email" {
  description = "Optional. An address for spike alerts (and, later, the weekly report). Leave empty to skip email. Never put it in a file in the repository: pass it with TF_VAR_alert_email."
  type        = string
  default     = ""
}

variable "spike_threshold" {
  description = "Clicks on one link within 5 minutes that trigger a spike alert."
  type        = number
  default     = 20
}
