data "aws_availability_zones" "available" {
  state = "available"
}

resource "aws_vpc" "this" {
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = "${var.name}-db" }
}

resource "aws_subnet" "private" {
  count             = 2
  vpc_id            = aws_vpc.this.id
  availability_zone = data.aws_availability_zones.available.names[count.index]
  cidr_block        = cidrsubnet(var.vpc_cidr, 8, count.index + 10)
  tags              = { Name = "${var.name}-db-${count.index + 1}" }
}

resource "aws_security_group" "database" {
  name        = "${var.name}-aurora"
  description = "Aurora has no public ingress; Lambda application access is through RDS Data API."
  vpc_id      = aws_vpc.this.id
  # No ingress rules: application Lambdas use the HTTPS Data API and are not attached to this VPC.
  tags = { Name = "${var.name}-aurora" }
}
