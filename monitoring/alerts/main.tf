# ── monitoring/alerts (Lab 6 Task 3) ─────────────────────────────────────────
# A separate Terraform root from infrastructure/environments/dev, so its state
# never mixes with the platform stack. State is written to terraform.tfstate in
# this folder; *.tfstate is gitignored. Do not commit it.
#
# Tiers (see alerts.md for the full specification):
#   P1  page the on-call engineer and the manager       -> northstar-alert-p1-page
#   P2  page the on-call engineer                       -> northstar-alert-p2-oncall
#   P3  Slack channel plus a ticket                     -> northstar-alert-p3-ticket
#   P4  ticket only, reviewed in the weekly queue       -> northstar-alert-p4-backlog
#
# The SNS topics have no subscriptions yet. Subscribe the real endpoints (pager
# integration, on-call email, Slack via AWS Chatbot) before this is production.
# Alarms still change state and show in the console without subscriptions.
#
# Every ModelLatency threshold is in MICROSECONDS. 200 ms = 200000.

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
  region = var.aws_region

  default_tags {
    tags = {
      Project     = "northstar"
      Environment = "dev"
      ManagedBy   = "terraform"
      Layer       = "monitoring-alerts"
    }
  }
}

variable "aws_region" {
  description = "Region of the endpoint and the alarms"
  type        = string
  default     = "us-east-1"
}

variable "endpoint_name" {
  description = "SageMaker endpoint the alarms watch"
  type        = string
  default     = "northstar-churn-prod"
}

variable "glue_job_names" {
  description = "Glue jobs whose failures page P3 through EventBridge"
  type        = list(string)
  default     = ["northstar-dev-transform", "northstar-dev-feature-engineer"]
}

locals {
  metrics_namespace = "NorthStar/ChurnModel"
}

# ── Tier topics ──────────────────────────────────────────────────────────────

resource "aws_sns_topic" "p1" {
  name = "northstar-alert-p1-page"
}

resource "aws_sns_topic" "p2" {
  name = "northstar-alert-p2-oncall"
}

resource "aws_sns_topic" "p3" {
  name = "northstar-alert-p3-ticket"
}

resource "aws_sns_topic" "p4" {
  name = "northstar-alert-p4-backlog"
}

# EventBridge needs permission to publish to the P3 topic.
resource "aws_sns_topic_policy" "p3" {
  arn = aws_sns_topic.p3.arn

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "AllowEventBridgeGluePublish"
      Effect    = "Allow"
      Principal = { Service = "events.amazonaws.com" }
      Action    = "sns:Publish"
      Resource  = aws_sns_topic.p3.arn
    }]
  })
}

# ── P1: endpoint is returning errors to callers ──────────────────────────────

resource "aws_cloudwatch_metric_alarm" "p1_endpoint_5xx" {
  alarm_name          = "northstar-p1-endpoint-5xx"
  alarm_description    = "P1: champion returned >= 5 server errors per minute in 2 of 3 minutes. Customers are not getting scores."
  namespace           = "AWS/SageMaker"
  metric_name         = "Invocation5XXErrors"
  statistic           = "Sum"
  period              = 60
  evaluation_periods  = 3
  datapoints_to_alarm = 2
  threshold           = 5
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"

  dimensions = {
    EndpointName = var.endpoint_name
    VariantName  = "champion"
  }

  alarm_actions = [aws_sns_topic.p1.arn]
  ok_actions    = [aws_sns_topic.p1.arn]
}

# P1: p95 above 500 ms (500000 us) for 5 consecutive minutes. Runbook B trigger.
resource "aws_cloudwatch_metric_alarm" "p1_champion_latency_p95_500ms" {
  alarm_name          = "northstar-p1-champion-latency-p95-500ms"
  alarm_description   = "P1: champion p95 ModelLatency above 500 ms (500000 us) for 5 consecutive minutes. Runbook B."
  namespace           = "AWS/SageMaker"
  metric_name         = "ModelLatency"
  extended_statistic  = "p95"
  unit                = "Microseconds"
  period              = 60
  evaluation_periods  = 5
  datapoints_to_alarm = 5
  threshold           = 500000
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"

  dimensions = {
    EndpointName = var.endpoint_name
    VariantName  = "champion"
  }

  alarm_actions = [aws_sns_topic.p1.arn]
  ok_actions    = [aws_sns_topic.p1.arn]
}

# ── P2: latency has crossed the rollback line on production traffic ─────────

resource "aws_cloudwatch_metric_alarm" "p2_champion_latency_p95" {
  alarm_name          = "northstar-p2-champion-latency-p95"
  alarm_description    = "P2: champion p95 ModelLatency above 200 ms (200000 us) in 2 of 3 minutes. Cold starts can trip this for about a minute after a deploy."
  namespace           = "AWS/SageMaker"
  metric_name         = "ModelLatency"
  extended_statistic  = "p95"
  unit                = "Microseconds"
  period              = 60
  evaluation_periods  = 3
  datapoints_to_alarm = 2
  threshold           = 200000
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"

  dimensions = {
    EndpointName = var.endpoint_name
    VariantName  = "champion"
  }

  alarm_actions = [aws_sns_topic.p2.arn]
  ok_actions    = [aws_sns_topic.p2.arn]
}

# ── P3: capacity and model-layer signals (ticket plus Slack, not a page) ─────

resource "aws_cloudwatch_metric_alarm" "p3_endpoint_cpu_high" {
  alarm_name          = "northstar-p3-endpoint-cpu-high"
  alarm_description    = "P3: champion instance CPU above 80% for 3 of 3 five-minute periods. Scale or resize, it is not an outage yet."
  namespace           = "/aws/sagemaker/Endpoints"
  metric_name         = "CPUUtilization"
  statistic           = "Average"
  period              = 300
  evaluation_periods  = 3
  threshold           = 80
  comparison_operator = "GreaterThanThreshold"
  treat_missing_data  = "notBreaching"

  dimensions = {
    EndpointName = var.endpoint_name
    VariantName  = "champion"
  }

  alarm_actions = [aws_sns_topic.p3.arn]
  ok_actions    = [aws_sns_topic.p3.arn]
}

resource "aws_cloudwatch_metric_alarm" "p3_model_drift_detected" {
  alarm_name          = "northstar-p3-model-drift-detected"
  alarm_description    = "P3: the Evidently drift run flagged at least one feature (DriftDetected >= 1). Suppressed during a scheduled retraining window (see alerts.md)."
  namespace           = local.metrics_namespace
  metric_name         = "DriftDetected"
  statistic           = "Maximum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"

  dimensions = {
    EndpointName = var.endpoint_name
  }

  alarm_actions = [aws_sns_topic.p3.arn]
  ok_actions    = [aws_sns_topic.p3.arn]
}

resource "aws_cloudwatch_metric_alarm" "p3_glue_last_run_failed" {
  for_each = toset(var.glue_job_names)

  alarm_name          = "northstar-p3-glue-last-run-failed-${each.value}"
  alarm_description    = "P3: the most recent run of ${each.value} did not succeed, as published by publish_metrics.py. Glue task metrics can miss driver failures, so this is a backup to the EventBridge rule below."
  namespace           = local.metrics_namespace
  metric_name         = "GlueJobRunSucceeded"
  statistic           = "Minimum"
  period              = 3600
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "LessThanThreshold"
  treat_missing_data  = "notBreaching"

  dimensions = {
    JobName = each.value
  }

  alarm_actions = [aws_sns_topic.p3.arn]
  ok_actions    = [aws_sns_topic.p3.arn]
}

# The primary Glue signal. A state change from the job itself, not a task metric.
resource "aws_cloudwatch_event_rule" "glue_job_failed" {
  name        = "northstar-p3-glue-job-state-failed"
  description = "P3: a northstar Glue job ended in FAILED, ERROR, or TIMEOUT"

  event_pattern = jsonencode({
    source        = ["aws.glue"]
    "detail-type" = ["Glue Job State Change"]
    detail = {
      jobName = var.glue_job_names
      state   = ["FAILED", "ERROR", "TIMEOUT"]
    }
  })
}

resource "aws_cloudwatch_event_target" "glue_job_failed_p3" {
  rule      = aws_cloudwatch_event_rule.glue_job_failed.name
  target_id = "northstar-p3-ticket"
  arn       = aws_sns_topic.p3.arn
}
