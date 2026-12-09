locals {
  queue_names = toset(["documents", "agent", "calculations", "optimizer", "mail", "billing", "render", "outbox", "default"])
}

resource "aws_sqs_queue" "dlq" {
  for_each                  = local.queue_names
  name                      = "${var.name}-${each.key}-dlq"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
}

resource "aws_sqs_queue" "work" {
  for_each = local.queue_names
  name     = "${var.name}-${each.key}"
  # Lambda worker timeout is capped at 900s; AWS recommends at least 6x that
  # timeout for SQS event source mappings so a running invocation is not redelivered.
  visibility_timeout_seconds = 5400
  message_retention_seconds  = 345600
  receive_wait_time_seconds  = 20
  sqs_managed_sse_enabled    = true
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dlq[each.key].arn
    maxReceiveCount     = 5
  })
}
