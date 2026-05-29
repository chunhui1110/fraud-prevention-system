terraform {
  required_version = ">= 1.6.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
  backend "s3" {
    bucket = "fraud-system-terraform-state"
    key    = "prod/terraform.tfstate"
    region = "ap-northeast-1"
  }
}

provider "aws" {
  region = var.aws_region
}

# ─── VPC ──────────────────────────────────────────────────
module "vpc" {
  source  = "terraform-aws-modules/vpc/aws"
  version = "~> 5.0"

  name = "fraud-system-vpc"
  cidr = "10.0.0.0/16"

  azs             = ["${var.aws_region}a", "${var.aws_region}c"]
  private_subnets = ["10.0.1.0/24", "10.0.2.0/24"]
  public_subnets  = ["10.0.101.0/24", "10.0.102.0/24"]

  enable_nat_gateway   = true
  single_nat_gateway   = false   # 高可用：每個 AZ 一個 NAT
  enable_dns_hostnames = true

  tags = local.common_tags
}

# ─── EKS 叢集 ─────────────────────────────────────────────
module "eks" {
  source  = "terraform-aws-modules/eks/aws"
  version = "~> 20.0"

  cluster_name    = "fraud-prevention"
  cluster_version = "1.29"

  vpc_id     = module.vpc.vpc_id
  subnet_ids = module.vpc.private_subnets

  # 一般服務節點池
  eks_managed_node_groups = {
    general = {
      instance_types = ["c5.xlarge"]
      min_size       = 3
      max_size       = 20
      desired_size   = 3
      labels = { workload = "general" }
    }

    # ML 推論節點池（GPU）
    ml_inference = {
      instance_types = ["g4dn.xlarge"]
      min_size       = 1
      max_size       = 5
      desired_size   = 1
      taints = [{
        key    = "nvidia.com/gpu"
        value  = "true"
        effect = "NO_SCHEDULE"
      }]
      labels = { workload = "ml-inference" }
    }
  }

  tags = local.common_tags
}

# ─── RDS PostgreSQL ────────────────────────────────────────
resource "aws_db_instance" "fraud_db" {
  identifier        = "fraud-prevention-db"
  engine            = "postgres"
  engine_version    = "15.4"
  instance_class    = "db.r6g.large"
  allocated_storage = 100
  storage_encrypted = true

  db_name  = "fraud_db"
  username = "fraud"
  password = var.db_password  # 從 AWS Secrets Manager 讀取

  multi_az               = true   # 高可用
  db_subnet_group_name   = aws_db_subnet_group.fraud.name
  vpc_security_group_ids = [aws_security_group.rds.id]

  backup_retention_period = 7
  deletion_protection     = true

  tags = local.common_tags
}

resource "aws_db_subnet_group" "fraud" {
  name       = "fraud-db-subnet"
  subnet_ids = module.vpc.private_subnets
}

# ─── ElastiCache Redis ─────────────────────────────────────
resource "aws_elasticache_replication_group" "fraud_cache" {
  replication_group_id = "fraud-feature-cache"
  description          = "特徵快取 Redis 叢集"
  node_type            = "cache.r6g.large"
  num_cache_clusters   = 3
  automatic_failover_enabled = true

  subnet_group_name  = aws_elasticache_subnet_group.fraud.name
  security_group_ids = [aws_security_group.redis.id]

  at_rest_encryption_enabled = true
  transit_encryption_enabled = true

  tags = local.common_tags
}

resource "aws_elasticache_subnet_group" "fraud" {
  name       = "fraud-cache-subnet"
  subnet_ids = module.vpc.private_subnets
}

# ─── MSK (Managed Kafka) ──────────────────────────────────
resource "aws_msk_cluster" "fraud_events" {
  cluster_name           = "fraud-events"
  kafka_version          = "3.5.1"
  number_of_broker_nodes = 3

  broker_node_group_info {
    instance_type   = "kafka.m5.large"
    client_subnets  = module.vpc.private_subnets
    storage_info {
      ebs_storage_info { volume_size = 100 }
    }
  }

  encryption_info {
    encryption_in_transit {
      client_broker = "TLS"
    }
  }

  tags = local.common_tags
}

# ─── S3（模型儲存）─────────────────────────────────────────
resource "aws_s3_bucket" "ml_models" {
  bucket = "fraud-system-ml-models-${var.environment}"
  tags   = local.common_tags
}

resource "aws_s3_bucket_versioning" "ml_models" {
  bucket = aws_s3_bucket.ml_models.id
  versioning_configuration { status = "Enabled" }
}

locals {
  common_tags = {
    Project     = "fraud-prevention-system"
    Environment = var.environment
    ManagedBy   = "terraform"
  }
}
