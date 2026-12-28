# Cloud-side one-shot expiration works even if SSH or cloud-init is broken.
# The role can terminate only the exact test instance, not other resources.
resource "aws_scheduler_schedule_group" "expiry" {
  name = local.prefix
}

# Proof-only adaptation: owner creates the exact narrowly scoped role before plan.
# Its tag-limited terminate grant is independent of the deployer. No IAM writes.
data "aws_iam_role" "expiry" {
  name = "${local.prefix}-expiry"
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
    role_arn = data.aws_iam_role.expiry.arn
    input    = jsonencode({ InstanceIds = [aws_instance.test.id] })
    retry_policy {
      maximum_event_age_in_seconds = 900
      maximum_retry_attempts       = 2
    }
  }
}
