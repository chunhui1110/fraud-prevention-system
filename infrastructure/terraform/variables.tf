variable "aws_region" {
  description = "AWS 部署區域"
  type        = string
  default     = "ap-northeast-1"   # 東京（最接近台灣）
}

variable "environment" {
  description = "部署環境"
  type        = string
  default     = "prod"
  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment 必須是 dev、staging 或 prod"
  }
}

variable "db_password" {
  description = "資料庫密碼（從 Secrets Manager 讀取）"
  type        = string
  sensitive   = true
}
