# Cloud-side one-shot expiration works even if SSH or cloud-init is broken.
# The role can terminate only the exact test instance, not other resources.
resource "aws_scheduler_schedule_group" "expiry" {
  name = local.prefix
}

resource "aws_iam_role" "expiry" {
  name = "${local.prefix}-expiry"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "scheduler.amazonaws.com" }
      Action    = "sts:AssumeRole"
      Condition = {
        StringEquals = { "aws:SourceAccount" = data.aws_caller_identity.current.account_id }
        ArnEquals    = { "aws:SourceArn" = aws_scheduler_schedule_group.expiry.arn }
      }
    }]
  })
}

resource "aws_iam_role_policy" "expiry" {
  name = "${local.prefix}-terminate-only"
  role = aws_iam_role.expiry.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "ec2:TerminateInstances"
      Resource = aws_instance.test.arn
    }]
  })
}

resource "aws_scheduler_schedule" "expiry" {
  name                         = "terminate-instance"
  group_name                   = aws_scheduler_schedule_group.expiry.name
  schedule_expression          = "at(${substr(var.expires_at, 0, 19)})"
  schedule_expression_timezone = "UTC"
  action_after_completion      = "DELETE"
  state                        = "ENABLED"
  flexible_time_window {
    mode = "OFF"
  }
  target {
    arn      = "arn:aws:scheduler:::aws-sdk:ec2:terminateInstances"
    role_arn = aws_iam_role.expiry.arn
    input    = jsonencode({ InstanceIds = [aws_instance.test.id] })
    retry_policy {
      maximum_event_age_in_seconds = 900
      maximum_retry_attempts       = 2
    }
  }
  depends_on = [aws_iam_role_policy.expiry]
}
