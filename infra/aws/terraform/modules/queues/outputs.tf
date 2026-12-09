output "queue_urls" { value = { for key, queue in aws_sqs_queue.work : key => queue.url } }
output "queue_arns" { value = { for key, queue in aws_sqs_queue.work : key => queue.arn } }
output "dead_letter_arns" { value = { for key, queue in aws_sqs_queue.dlq : key => queue.arn } }
