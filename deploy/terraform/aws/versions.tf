terraform {
  required_version = ">= 1.6.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.60"
    }
    # random/archive providers were only used by the now-deleted
    # modules/deploy_bridge (random_password for the HMAC secret, archive_file
    # to zip the Lambda source) — dropped along with the VM/deploy-bridge
    # removal. See ./README.md's known-gaps section.
  }
}
