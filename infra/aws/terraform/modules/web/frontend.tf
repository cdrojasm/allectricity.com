data "aws_caller_identity" "current" {}

data "aws_cloudfront_cache_policy" "api_disabled" {
  name = "Managed-CachingDisabled"
}

data "aws_cloudfront_origin_request_policy" "api_all_viewer_except_host" {
  name = "Managed-AllViewerExceptHostHeader"
}

data "aws_cloudfront_response_headers_policy" "security" {
  name = "Managed-SecurityHeadersPolicy"
}

resource "aws_s3_bucket" "frontend" {
  count         = var.enabled ? 1 : 0
  bucket        = "${var.name}-frontend"
  force_destroy = false
}

resource "aws_s3_bucket_public_access_block" "frontend" {
  count                   = var.enabled ? 1 : 0
  bucket                  = aws_s3_bucket.frontend[0].id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "frontend" {
  count  = var.enabled ? 1 : 0
  bucket = aws_s3_bucket.frontend[0].id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "frontend" {
  count  = var.enabled ? 1 : 0
  bucket = aws_s3_bucket.frontend[0].id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_versioning" "frontend" {
  count  = var.enabled ? 1 : 0
  bucket = aws_s3_bucket.frontend[0].id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "frontend" {
  count  = var.enabled ? 1 : 0
  bucket = aws_s3_bucket.frontend[0].id

  rule {
    id     = "expire-noncurrent-frontend-assets"
    status = "Enabled"
    filter {}
    noncurrent_version_expiration {
      noncurrent_days = 30
    }
  }

  rule {
    id     = "expire-old-hashed-frontend-assets"
    status = "Enabled"
    filter {
      prefix = "assets/"
    }
    expiration {
      days = 400
    }
  }
}

resource "aws_cloudfront_origin_access_control" "frontend" {
  count                             = var.enabled ? 1 : 0
  name                              = "${var.name}-frontend-s3-oac"
  description                       = "Private S3 origin for ${var.name} frontend"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

resource "aws_cloudfront_function" "spa_routes" {
  count   = var.enabled ? 1 : 0
  name    = "${var.name}-frontend-spa-routes"
  runtime = "cloudfront-js-2.0"
  publish = true
  comment = "Route frontend domains and client-side SPA paths"

  code = <<-JS
    function handler(event) {
      var request = event.request;
      var host = request.headers.host.value;
      var isLandingHost = host === "allectricity.com" || host === "www.allectricity.com";

      if (/^\/(ayuda|terminos|privacidad)\/?$/.test(request.uri)) {
        request.uri = "/paginas.html";
      } else if (isLandingHost && request.uri === "/") {
        request.uri = "/landing.html";
      } else if (isLandingHost && !/\.[^/]+$/.test(request.uri)) {
        return {
          statusCode: 302,
          statusDescription: "Found",
          headers: {
            location: { value: "https://app.allectricity.com" + request.uri }
          }
        };
      } else if (!/\.[^/]+$/.test(request.uri)) {
        request.uri = "/index.html";
      }
      return request;
    }
  JS
}

resource "aws_cloudfront_cache_policy" "frontend_static" {
  count       = var.enabled ? 1 : 0
  name        = "${var.name}-frontend-static"
  comment     = "Static frontend cache with zero minimum TTL so index.html cache headers are respected"
  min_ttl     = 0
  default_ttl = 86400
  max_ttl     = 31536000

  parameters_in_cache_key_and_forwarded_to_origin {
    enable_accept_encoding_brotli = true
    enable_accept_encoding_gzip   = true
    cookies_config {
      cookie_behavior = "none"
    }
    headers_config {
      header_behavior = "none"
    }
    query_strings_config {
      query_string_behavior = "none"
    }
  }
}

resource "aws_s3_bucket" "frontend_logs" {
  count         = var.enabled ? 1 : 0
  bucket        = "${var.name}-frontend-logs"
  force_destroy = false
}

resource "aws_s3_bucket_public_access_block" "frontend_logs" {
  count                   = var.enabled ? 1 : 0
  bucket                  = aws_s3_bucket.frontend_logs[0].id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "frontend_logs" {
  count  = var.enabled ? 1 : 0
  bucket = aws_s3_bucket.frontend_logs[0].id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "frontend_logs" {
  count  = var.enabled ? 1 : 0
  bucket = aws_s3_bucket.frontend_logs[0].id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "frontend_logs" {
  count  = var.enabled ? 1 : 0
  bucket = aws_s3_bucket.frontend_logs[0].id

  rule {
    id     = "expire-frontend-access-logs"
    status = "Enabled"
    filter {
      prefix = "AWSLogs/"
    }
    expiration {
      days = var.log_retention_days
    }
  }
}

resource "aws_cloudfront_distribution" "frontend" {
  count               = var.enabled ? 1 : 0
  enabled             = true
  comment             = var.name
  default_root_object = "index.html"
  price_class         = "PriceClass_200"

  origin {
    domain_name              = aws_s3_bucket.frontend[0].bucket_regional_domain_name
    origin_id                = "${var.name}-frontend-s3"
    origin_access_control_id = aws_cloudfront_origin_access_control.frontend[0].id
  }

  origin {
    domain_name = var.api_origin_domain_name
    origin_id   = "${var.name}-api-gateway"
    custom_origin_config {
      http_port              = 80
      https_port             = 443
      origin_protocol_policy = "https-only"
      origin_ssl_protocols   = ["TLSv1.2"]
    }
  }

  default_cache_behavior {
    target_origin_id           = "${var.name}-frontend-s3"
    viewer_protocol_policy     = "redirect-to-https"
    allowed_methods            = ["GET", "HEAD", "OPTIONS"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    cache_policy_id            = aws_cloudfront_cache_policy.frontend_static[0].id
    response_headers_policy_id = data.aws_cloudfront_response_headers_policy.security.id

    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.spa_routes[0].arn
    }
  }

  ordered_cache_behavior {
    path_pattern               = "/api/*"
    target_origin_id           = "${var.name}-api-gateway"
    viewer_protocol_policy     = "redirect-to-https"
    allowed_methods            = ["DELETE", "GET", "HEAD", "OPTIONS", "PATCH", "POST", "PUT"]
    cached_methods             = ["GET", "HEAD"]
    compress                   = true
    cache_policy_id            = data.aws_cloudfront_cache_policy.api_disabled.id
    origin_request_policy_id   = data.aws_cloudfront_origin_request_policy.api_all_viewer_except_host.id
    response_headers_policy_id = data.aws_cloudfront_response_headers_policy.security.id
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    cloudfront_default_certificate = true
  }

  tags = {
    Name = "${var.name}-frontend"
  }

  depends_on = [
    aws_s3_bucket_public_access_block.frontend,
    aws_s3_bucket_ownership_controls.frontend,
    aws_s3_bucket_server_side_encryption_configuration.frontend,
    aws_s3_bucket_policy.frontend_logs,
  ]
}

resource "aws_s3_bucket_policy" "frontend" {
  count  = var.enabled ? 1 : 0
  bucket = aws_s3_bucket.frontend[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "AllowOnlyThisCloudFrontDistribution"
      Effect    = "Allow"
      Principal = { Service = "cloudfront.amazonaws.com" }
      Action    = "s3:GetObject"
      Resource  = "${aws_s3_bucket.frontend[0].arn}/*"
      Condition = {
        StringEquals = {
          "AWS:SourceArn"     = aws_cloudfront_distribution.frontend[0].arn
          "AWS:SourceAccount" = var.account_id
        }
      }
    }]
  })
}

resource "aws_s3_bucket_policy" "frontend_logs" {
  count  = var.enabled ? 1 : 0
  bucket = aws_s3_bucket.frontend_logs[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "AWSLogDeliveryAclCheck"
        Effect    = "Allow"
        Principal = { Service = "delivery.logs.amazonaws.com" }
        Action    = ["s3:GetBucketAcl", "s3:ListBucket"]
        Resource  = aws_s3_bucket.frontend_logs[0].arn
        Condition = {
          StringEquals = { "aws:SourceAccount" = var.account_id }
          ArnLike      = { "aws:SourceArn" = "arn:aws:logs:${var.region}:${var.account_id}:delivery-source:*" }
        }
      },
      {
        Sid       = "AWSLogDeliveryWrite"
        Effect    = "Allow"
        Principal = { Service = "delivery.logs.amazonaws.com" }
        Action    = "s3:PutObject"
        Resource  = "${aws_s3_bucket.frontend_logs[0].arn}/AWSLogs/*"
        Condition = {
          StringEquals = {
            "s3:x-amz-acl"      = "bucket-owner-full-control"
            "aws:SourceAccount" = var.account_id
          }
          ArnLike = { "aws:SourceArn" = "arn:aws:logs:${var.region}:${var.account_id}:delivery-source:*" }
        }
      }
    ]
  })
}

resource "aws_cloudwatch_log_delivery_source" "frontend" {
  count        = var.enabled ? 1 : 0
  region       = var.region
  name         = "${var.name}-frontend-access-logs"
  log_type     = "ACCESS_LOGS"
  resource_arn = aws_cloudfront_distribution.frontend[0].arn
}

resource "aws_cloudwatch_log_delivery_destination" "frontend" {
  count         = var.enabled ? 1 : 0
  region        = var.region
  name          = "${var.name}-frontend-access-logs"
  output_format = "json"

  delivery_destination_configuration {
    # Give CloudFront a bucket prefix so AWS does not inject its implicit
    # AWSLogs/{account-id}/CloudFront suffix into the delivery configuration.
    destination_resource_arn = "${aws_s3_bucket.frontend_logs[0].arn}/AWSLogs"
  }
}

resource "aws_cloudwatch_log_delivery_destination_policy" "frontend" {
  count                     = var.enabled ? 1 : 0
  region                    = var.region
  delivery_destination_name = aws_cloudwatch_log_delivery_destination.frontend[0].name
  delivery_destination_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "AllowCreateDeliveryFromThisAccount"
      Effect    = "Allow"
      Principal = { AWS = var.account_id }
      Action    = ["logs:CreateDelivery"]
      Resource  = aws_cloudwatch_log_delivery_destination.frontend[0].arn
    }]
  })
}

resource "aws_cloudwatch_log_delivery" "frontend" {
  count                    = var.enabled ? 1 : 0
  region                   = var.region
  delivery_source_name     = aws_cloudwatch_log_delivery_source.frontend[0].name
  delivery_destination_arn = aws_cloudwatch_log_delivery_destination.frontend[0].arn
  record_fields = [
    "date",
    "time",
    "x-edge-location",
    "sc-status",
    "cs-method",
    "cs-uri-stem",
    "time-taken",
    "x-edge-result-type",
    "ssl-protocol",
  ]

  s3_delivery_configuration {
    enable_hive_compatible_path = true
    suffix_path                 = ""
  }

  depends_on = [
    aws_cloudwatch_log_delivery_destination_policy.frontend,
    aws_s3_bucket_policy.frontend_logs,
  ]
}
