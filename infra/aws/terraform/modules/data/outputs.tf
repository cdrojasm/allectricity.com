output "cluster_arn" { value = aws_rds_cluster.this.arn }
output "cluster_endpoint" { value = aws_rds_cluster.this.endpoint }
output "master_user_secret_arn" { value = aws_rds_cluster.this.master_user_secret[0].secret_arn }
output "database_name" { value = aws_rds_cluster.this.database_name }
