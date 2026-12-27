output "public_ip" {
  description = "Ephemeral public IPv4, only accessible from ssh_source_cidr."
  value       = aws_instance.test.public_ip
}
output "ssh_user" {
  description = "Default Ubuntu SSH account; key authentication only."
  value       = "ubuntu"
}
output "instance_id" { value = aws_instance.test.id }
output "expires_at" { value = var.expires_at }
output "run_id" { value = var.run_id }
output "expiry_schedule" {
  description = "Absolute cloud-side termination backstop; verify before testing."
  value       = aws_scheduler_schedule.expiry.arn
}
output "root_volume_id" {
  description = "Record for explicit post-destroy absence verification."
  value       = aws_instance.test.root_block_device[0].volume_id
}
output "vpc_id" {
  description = "Record for post-destroy verification."
  value       = aws_vpc.test.id
}
