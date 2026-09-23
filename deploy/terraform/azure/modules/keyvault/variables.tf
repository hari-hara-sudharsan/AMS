variable "name_prefix" { type = string }
variable "location" { type = string }
variable "resource_group_name" { type = string }
variable "tenant_id" { type = string }
variable "pe_subnet_id" { type = string }
variable "vnet_id" { type = string }
variable "admin_object_id" { type = string }
variable "secrets" {
  type      = map(string)
  sensitive = true
  default   = {}
}
variable "public_network_access_enabled" {
  description = "Live prod uses PRIVATE-only (false). Default true so Terraform can seed secrets from a laptop; set false + seed from within the VNet for prod parity."
  type        = bool
  default     = true
}
variable "network_default_action" {
  type    = string
  default = "Allow"
}
variable "tags" { type = map(string) }
