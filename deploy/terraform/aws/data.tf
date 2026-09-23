# External resources that already exist and are NOT managed by this stack.
# We only READ them (account/region context) to wire the app together.

data "aws_caller_identity" "current" {}

data "aws_region" "current" {}

# NOTE: there used to be an `aws_ami.al2023` data source here for the backend
# VM (modules/vm_backend). That VM — and this data source — were removed
# once every service became a container image run by ECS Fargate; see
# ./README.md's known-gaps section.
