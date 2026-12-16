data "aws_sns_topic" "rest_api" {
  name   = "rest-api"
  region = var.region
}

data "aws_sns_topic" "extended_support_alarms" {
  name   = "extended-support-sns-topic"
  region = var.region
}

data "aws_sns_topic" "lpa_data_api" {
  name   = "CloudWatch-LPA-Data-to-PagerDuty-${var.environment.account_name}-${var.region}"
  region = var.region
}

resource "aws_cloudwatch_metric_alarm" "rest_api_5xx_errors" {
  actions_enabled     = true
  alarm_actions       = [data.aws_sns_topic.rest_api.arn, data.aws_sns_topic.extended_support_alarms.arn]
  alarm_description   = "Number of 5XX Errors returned for LPA Data Rest API in ${terraform.workspace} in ${var.region}"
  alarm_name          = "lpa-${var.environment_name}-rest-api-5xx-errors"
  comparison_operator = "GreaterThanThreshold"
  datapoints_to_alarm = 2
  dimensions = {
    ApiName = "lpa-${terraform.workspace}"
  }
  evaluation_periods        = 5
  insufficient_data_actions = []
  metric_name               = "5XXError"
  namespace                 = "AWS/ApiGateway"
  ok_actions                = [data.aws_sns_topic.rest_api.arn]
  period                    = 60
  statistic                 = "Sum"
  threshold                 = 1
  treat_missing_data        = "notBreaching"
  region                    = var.region
}

resource "aws_cloudwatch_metric_alarm" "rest_api_high_count" {
  actions_enabled     = true
  alarm_actions       = [data.aws_sns_topic.rest_api.arn, data.aws_sns_topic.extended_support_alarms.arn]
  alarm_description   = "Number of requests for LPA Data Rest API in ${terraform.workspace} in ${var.region}"
  alarm_name          = "lpa-${var.environment_name}-rest-api-high-count"
  comparison_operator = "GreaterThanThreshold"
  datapoints_to_alarm = 2
  dimensions = {
    ApiName = "lpa-${terraform.workspace}"
  }
  evaluation_periods        = 5
  insufficient_data_actions = []
  metric_name               = "Count"
  namespace                 = "AWS/ApiGateway"
  ok_actions                = [data.aws_sns_topic.rest_api.arn]
  period                    = 60
  statistic                 = "Sum"
  threshold                 = 1000
  treat_missing_data        = "notBreaching"
  region                    = var.region
}

resource "aws_cloudwatch_metric_alarm" "rest_api_slow_response" {
  count               = var.environment.is_production ? 1 : 0
  actions_enabled     = true
  alarm_actions       = [data.aws_sns_topic.lpa_data_api.arn, data.aws_sns_topic.extended_support_alarms.arn]
  alarm_description   = "Average response time over a minute for LPA Data Rest API in ${terraform.workspace} in ${var.region}"
  alarm_name          = "lpa-${var.environment_name}-rest-api-slow-response"
  comparison_operator = "GreaterThanThreshold"
  datapoints_to_alarm = 2
  dimensions = {
    ApiName = "lpa-${terraform.workspace}"
  }
  evaluation_periods        = 2
  insufficient_data_actions = []
  metric_name               = "Latency"
  namespace                 = "AWS/ApiGateway"
  ok_actions                = [data.aws_sns_topic.lpa_data_api.arn]
  period                    = 60
  statistic                 = "Average"
  threshold                 = 3500
  treat_missing_data        = "notBreaching"
  region                    = var.region
}
