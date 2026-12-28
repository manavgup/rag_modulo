output "instance_id" {
  description = "EC2 instance ID"
  value       = aws_instance.e2e.id
}

output "public_ip" {
  description = "Public IP address of the E2E instance"
  value       = aws_instance.e2e.public_ip
}

output "vpc_id" {
  description = "VPC ID created for this run"
  value       = aws_vpc.e2e.id
}

output "subnet_id" {
  description = "Subnet ID created for this run"
  value       = aws_subnet.e2e.id
}

output "security_group_id" {
  description = "Security group ID created for this run"
  value       = aws_security_group.e2e.id
}

output "ami_id" {
  description = "AMI ID used for the instance"
  value       = data.aws_ami.ubuntu.id
}

output "run_id" {
  description = "Run identifier for this deployment"
  value       = var.run_id
}

output "ssh_private_key" {
  description = "SSH private key for connecting to the instance"
  value       = tls_private_key.e2e.private_key_pem
  sensitive   = true
}

output "ssh_user" {
  description = "SSH username"
  value       = "ubuntu"
}
